"""Posts on the app's own social-media accounts (Instagram, TikTok), planned, made, approved and published here.

- Plan: the slots of the next PLAN_AHEAD become posts as their time comes near - by default one video a day at 18:00
  (`DEFAULT_SLOTS`, owner's call 2026-12-26, was 3; 2026-12-16: no carousels; "any" = the maker picks; changed in the
  admin app, tab "Promo"); a slot within SLOT_GAP of a post that already exists that day is left out, and no day gets
  more posts than it has slots. Each post gets a first revision in the queue. Owner's wish 2026-12-15:
  a factory for viral posts - posts are made a day or two before they go out, by makers who know every earlier post.
- Make: the promo worker (Claude Code + the render tools in their own container on the server, not part of this repo)
  polls `/api/promo-worker/next` with the shared `PROMO_WORKER_TOKEN`, gets one queued revision, finds its own idea
  (no ideas list, no playbook - it reads every earlier post, number and website visit itself: promo_insights), renders,
  and uploads the files + caption once it is satisfied. Only from inside the server (requests through nginx carry
  X-Real-IP and are refused). The maker's own requests (knowledge, platform reads, sound search) carry `job_key`, valid
  only while its revision is being made - it never holds the worker's token. Winners: the admin stars posted posts
  that did well (`winner`).
- Review: the admin app plays the video / slides the carousel, then approves (goes out at the slot), approves "now"
  (goes out at once), asks for a revision with feedback (a new revision, the old ones stay) or skips it. A post with
  nothing ready `RETRY_BEFORE` its slot (its making failed) is queued once more by itself, and every failed revision
  tries again by itself (`AUTO_RETRIES`, `AUTO_RETRY_AFTER` apart, the worker sees the last error) - owner's call
  2026-12-08: it must never just stop and wait for someone to notice; the admin app notifies when it really gives up
  (/api/admin/alerts). The worker's reviewers
  hand over what they still see after the last fix round (`review`: "open" = the suggested revision, "minor" = smaller
  points) instead of failing the post (report #75).
- Claude's plan limit: the worker runs on the owner's Claude subscription. It sends the plan's usage (5-hour session
  and week, % + reset) with every poll - shown in the admin app, never a reason to stop (owner's call 2026-12-15: "no
  limit"). Only Claude's own hard limit stops a job: it goes back into the queue and the worker waits for the reset
  (`paused_until`). The admin's switch (`work`) stops everything.
- Publish: at the slot an approved post goes to its platforms' channels (`promo_channels.py`: Instagram Reels / carousels,
  TikTok videos; keys in the server's .env, empty = off). Sending runs as a task of its own with its own session
  (`start_publish`), status "publishing"; the ids a platform gives are saved in `PromoPost.result` at once, so a
  restart resumes (Instagram: the container's status_code) and never sends a post without saved ids a second time
  (it fails with a hint). No channel for a platform (off, or TikTok photo carousels until the domain is verified) =
  "manual": the admin app shares the files and marks it posted by hand. Instagram fetches the files from the signed
  public route `/api/promo-public/<rev>/<i>/<sig>.jpg|mp4` (slides converted to JPEG there, nothing extra stored).

- Learn: the platforms' numbers of posted posts and the makers' knowledge (every post, revision, number, website visit /
  Play tap, signup per day as one SQLite file; any revision's files; read-only platform requests) live in
  promo_insights.py. Instagram sounds: a maker may pick a library track Instagram adds when the Reel goes out; it
  delivers the video without our music (`plain`) for that and a preview with the track (`preview`) for the admin.

Files live under promo/<post>/r<number>/ (served only by the admin API, with Range for the video player); revisions
that weren't posted lose their files `PURGE_DAYS` after the post is done, the posted ones after `KEEP_DAYS`.
"""
import asyncio
import functools
import hmac
import json
import logging
import os
import re
import secrets
from collections import Counter
from datetime import datetime, timedelta, timezone

from quart import Response, g, jsonify, request
from sqlalchemy import func, select

from .blobs import BlobUnavailable, MemoryStore
from .db import Config, PromoPost, PromoRevision, utcnow
from .limits import SERVER_TZ
from .promo_channels import Channel, ChannelError, default_channels, instagram_jpeg, sound_link  # noqa: F401

log = logging.getLogger(__name__)

KINDS = ("video", "carousel")
SLOT_KINDS = KINDS + ("any",)       # "any": the maker picks
PLATFORMS = ("instagram", "tiktok")
LANGS = ("en", "de")
SLIDES = 2                          # images of a carousel
MAX_CAPTION = 2200                  # Instagram's and TikTok's limit
MAX_HASHTAGS = 5                    # Instagram allows at most 5 since 2025-12
MAX_VIDEO = 150 * 1024 * 1024
MAX_IMAGE = 15 * 1024 * 1024
SOUND_VOLUME = 20                   # Instagram's sound under our voice (1-100) when the maker names none
MAX_SOUND_CALLS = 40                # the maker's searches per revision
MAX_REVIEW_ITEMS = 12               # points per list in a revision's `review`
MAX_REVIEW_TEXT = 800
STALE_HOURS = 3                     # a revision "making" this long: the worker died - failed
RETRY_BEFORE = timedelta(hours=12)
AUTO_RETRIES = 2                    # a failed revision is tried again by itself this often (per post, reset by success)
AUTO_RETRY_AFTER = timedelta(minutes=20)
WORKER_SEEN = 120                   # seconds: the worker counts as online
PURGE_DAYS = 7
KEEP_DAYS = 90
TICK_SECONDS = 30
PREFIX = "promo/"

# (weekday 0 = Monday, "HH:MM" Berlin, kind) - one a day (owner's call 2026-12-26, was 3), only videos (2026-12-16)
DEFAULT_SLOTS = [(d, "18:00", "video") for d in range(7)]
PLAN_AHEAD = timedelta(hours=48)    # slots become posts this long before they go out
SLOT_GAP = timedelta(minutes=90)    # a slot this close to a post of the same day that already exists is left out
CALENDAR_DAYS = 62                  # the longest range the calendar answers (the admin app asks for a month's 6 weeks)

# list filters of the admin app -> post statuses
GROUPS = {
    "review": ("review",),
    "making": ("making", "failed"),
    "planned": ("approved", "publishing", "manual", "failed"),
    "posted": ("posted", "skipped"),
}
ORDER_DESC = ("posted",)            # newest first; the others by their slot


def in_group(group):
    """"failed" is in two lists: with a revision its publishing failed - it stays in the plan with its past slot
    (approve / "now" tries again, a new slot reschedules); without one nothing was made yet - it stays in "making"."""
    cond = PromoPost.status.in_([x for x in GROUPS[group] if x != "failed"])
    if "failed" in GROUPS[group]:
        cond = cond | ((PromoPost.status == "failed") & ((PromoPost.revision > 0) == (group == "planned")))
    return cond


def iso(dt):
    return dt.isoformat() + "Z" if dt else None


def _hhmm(text):
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", str(text or "").strip())
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


# ---------------------------------------------------------------- settings (Config rows promo_*)

async def _config(s, key, default=""):
    row = await s.get(Config, key)
    return row.value if row is not None else default


async def _set_config(s, key, value):
    row = await s.get(Config, key)
    if row is None:
        s.add(Config(key=key, value=value))
    else:
        row.value = value


def _slots_text(slots):
    return ",".join(f"{d} {t} {k[0]}" for d, t, k in slots)


def _parse_slots(text):
    out = []
    for part in filter(None, (text or "").split(",")):
        d, t, k = part.split()
        out.append((int(d), t, {"v": "video", "c": "carousel"}.get(k, "any")))
    return out


async def settings(s):
    """{"on", "work", "lang", "slots": [{"day", "time", "kind"}]} - days 0 = Monday, Berlin time."""
    slots = _parse_slots(await _config(s, "promo_slots")) or DEFAULT_SLOTS
    return dict(on=await _config(s, "promo_on", "0") == "1", work=await _config(s, "promo_work", "1") == "1",
                lang=await _config(s, "promo_lang", "en"), slots=[dict(day=d, time=t, kind=k) for d, t, k in sorted(slots)])


async def save_settings(s, data, api_error):
    if "on" in data:
        await _set_config(s, "promo_on", "1" if data["on"] else "0")
    if "work" in data:
        await _set_config(s, "promo_work", "1" if data["work"] else "0")
    if "lang" in data:
        if data["lang"] not in LANGS:
            raise api_error("Sprache ungültig", "Invalid language")
        await _set_config(s, "promo_lang", data["lang"])
    if "slots" in data:
        slots = []
        for x in data["slots"] or []:
            day, time, kind = x.get("day"), _hhmm(x.get("time")), x.get("kind")
            if not isinstance(day, int) or not 0 <= day <= 6 or time is None or kind not in SLOT_KINDS:
                raise api_error("Termin ungültig", "Invalid slot")
            slots.append((day, time, kind))
        if not 1 <= len(slots) <= 35:
            raise api_error("1 bis 35 Termine pro Woche", "1 to 35 slots a week")
        await _set_config(s, "promo_slots", _slots_text(sorted(set(slots))))
    return await settings(s)


# ---------------------------------------------------------------- weeks and slots

def _local(dt_utc):
    return dt_utc.replace(tzinfo=timezone.utc).astimezone(SERVER_TZ)


def _utc(local):
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def week_of(dt_utc):
    y, w, _ = _local(dt_utc).isocalendar()
    return f"{y}-W{w:02d}"


def _monday(local_dt):
    d = local_dt.date() - timedelta(days=local_dt.weekday())
    return datetime(d.year, d.month, d.day, tzinfo=SERVER_TZ)


def week_slots(monday, slots):
    """[(slot_at UTC, kind)] of the week starting at that Monday (Berlin)."""
    out = []
    for d, t, k in slots:
        h, m = map(int, t.split(":"))
        day = monday + timedelta(days=d)
        out.append((_utc(datetime(day.year, day.month, day.day, h, m, tzinfo=SERVER_TZ)), k))
    return sorted(out)


async def make_week(s, monday, now=None):
    """Posts for the slots of the week starting at `monday` that are still ahead and don't exist yet; each gets its
    first revision in the queue. Returns the new posts."""
    now = now or utcnow()
    cfg = await settings(s)
    slots = [(x["day"], x["time"], x["kind"]) for x in cfg["slots"]]
    taken = set(await s.scalars(select(PromoPost.slot_at).where(PromoPost.week == week_of(_utc(monday + timedelta(hours=12))))))
    made = []
    for at, kind in week_slots(monday, slots):
        if at <= now or at in taken:
            continue
        post = PromoPost(kind=kind, slot_at=at, week=week_of(at), status="making")
        s.add(post)
        await s.flush()
        s.add(PromoRevision(post_id=post.id, number=1))
        made.append(post)
    return made


def free_slots(slots, existing, start, end):
    """[(slot_at UTC, kind)] of the weekly `slots` in (start, end] that get a post: none within SLOT_GAP of an
    `existing` post's slot (or of an earlier free one) on the same Berlin day, and none on a day that already has as
    many posts as slots (one a day: a day with a post at another time - posted, moved by hand - gets no second)."""
    taken, out = list(existing), []
    per_day = Counter(d for d, _, _ in slots)
    monday = _monday(_local(start))
    while _utc(monday) <= end:
        for at, kind in week_slots(monday, slots):
            day = _local(at).date()
            same_day = [x for x in taken if _local(x).date() == day]
            if start < at <= end and len(same_day) < per_day[day.weekday()] \
                    and not any(abs(at - x) <= SLOT_GAP for x in same_day):
                taken.append(at)
                out.append((at, kind))
        monday = _monday(monday + timedelta(days=7, hours=12))       # DST: a week isn't always 168 h
    return out


async def slots_near(s, start, end):
    """The slot times of every post around (start, end] - the ones free_slots keeps clear."""
    return list(await s.scalars(select(PromoPost.slot_at).where(
        PromoPost.slot_at > start - timedelta(days=1), PromoPost.slot_at <= end + timedelta(days=1))))


async def plan_ahead(s, now=None, ahead=PLAN_AHEAD, force=False):
    """The slots of the next `ahead` that have no post yet become posts (a first revision each in the queue). A slot
    within SLOT_GAP of a post already planned that Berlin day is left out (the old once-a-day posts keep their time),
    so is one on a day that has as many posts as slots already. Off while the automation is off (unless forced from the admin app)."""
    now = now or utcnow()
    cfg = await settings(s)
    if not cfg["on"] and not force:
        return []
    slots = [(x["day"], x["time"], x["kind"]) for x in cfg["slots"]]
    made = []
    for at, kind in free_slots(slots, await slots_near(s, now, now + ahead), now, now + ahead):
        post = PromoPost(kind=kind, slot_at=at, week=week_of(at), status="making")
        s.add(post)
        await s.flush()
        s.add(PromoRevision(post_id=post.id, number=1))
        made.append(post)
    return made


# ---------------------------------------------------------------- publishing

class Context:
    """What a channel sees while it publishes one post: config rows (committed at once - rotated tokens must never be
    lost), signed file URLs, the files, and the post's saved progress (`result` = {platform: {...}}). It has its own
    session: the publishing task never holds a write transaction while it waits for a platform."""

    def __init__(self, s, app, post, secret, resumed=False):
        self.s, self.app, self.post, self.secret = s, app, post, secret
        self.lock = app.promo_lock
        self.resumed = resumed
        try:
            self.result = json.loads(post.result or "{}")
        except ValueError:
            self.result = {}
        if not isinstance(self.result, dict):
            self.result = {}

    @staticmethod
    def now():
        return utcnow()

    async def config(self, key, default=""):
        return await _config(self.s, key, default)

    async def set_config(self, key, value):
        await _set_config(self.s, key, value)

    async def commit(self):
        await self.s.commit()

    def state(self, channel):
        entry = self.result.get(channel)
        return dict(entry) if isinstance(entry, dict) else {}

    async def save(self, channel, entry):
        """Progress of a channel (ids the platform gave), committed now."""
        self.result[channel] = entry
        self.post.result = json.dumps(self.result)
        await self.s.commit()

    def url(self, rev, index, ext):
        return f"{public_url()}/api/promo-public/{rev.id}/{index}/{sign(self.secret, rev.id, index)}.{ext}"

    @staticmethod
    def caption(rev):
        text = (rev.caption or "").strip()
        tags = (rev.hashtags or "").strip()
        return (text + ("\n\n" + tags if tags else ""))[:MAX_CAPTION]

    async def read(self, key):
        obj = await self.app.blobs.get(key)
        return obj[0] if obj else None

    async def size(self, key):
        st = await self.app.blobs.stat(key)
        return st[0] if st else None


def public_url():
    return os.environ.get("PUBLIC_URL", "https://momentum.mal-zeta.de").rstrip("/")


def sign(secret, rev_id, index):
    return hmac.new(secret.encode(), f"{rev_id}:{index}".encode(), "sha256").hexdigest()[:32]


async def public_secret(s):
    """Signs the public file URLs: PROMO_PUBLIC_SECRET, else one random value made once and kept in the config."""
    env = os.environ.get("PROMO_PUBLIC_SECRET", "")
    if env:
        return env
    value = await _config(s, "promo_public_secret")
    if not value:
        value = secrets.token_hex(32)
        await _set_config(s, "promo_public_secret", value)
        await s.commit()
    return value


def _result(post):
    try:
        out = json.loads(post.result or "{}")
    except ValueError:
        return {}
    return out if isinstance(out, dict) else {}


def _entry_done(entry):
    return isinstance(entry, dict) and bool(entry.get("id")) and not entry.get("error")


def _has_progress(entry):
    return isinstance(entry, dict) and any(entry.get(k) for k in ("creation_id", "publish_id"))


def _live_channels(app, post):
    wanted = [p for p in post.platforms.split(",") if p]
    return [app.promo_channels[p] for p in wanted if p in app.promo_channels and app.promo_channels[p].enabled
            and app.promo_channels[p].supports(post.kind)]


async def publish(s, app, post):
    """An approved post: no ready revision = failed, no channel for it = manual, else "publishing" (committed) and a
    task of its own does the sending - the request / the loop never waits for a platform."""
    rev = await current_revision(s, post)
    if rev is None:
        post.status = "failed"
        post.result = json.dumps({"error": "no ready revision"})
        return
    if not _live_channels(app, post):
        post.status = "manual"
        return
    post.status = "publishing"
    await s.commit()
    start_publish(app, post.id)


def start_publish(app, post_id, resumed=False):
    if post_id in app.promo_tasks:
        return
    task = asyncio.get_running_loop().create_task(_publish_task(app, post_id, resumed))
    app.promo_tasks[post_id] = task
    task.add_done_callback(lambda _t, i=post_id: app.promo_tasks.pop(i, None))


async def settle(app):
    """Waits for the running publishing tasks (tests)."""
    while app.promo_tasks:
        await asyncio.gather(*list(app.promo_tasks.values()), return_exceptions=True)


async def _publish_task(app, post_id, resumed):
    try:
        async with app.db.session() as s:
            post = await s.get(PromoPost, post_id)
            if post is not None and post.status == "publishing":
                await publish_now(s, app, post, resumed)
    except asyncio.CancelledError:
        raise                                       # shutdown: stays "publishing", the next start resumes it
    except Exception as e:                          # noqa: BLE001
        log.exception("publishing promo post %s crashed", post_id)
        async with app.db.session() as s:
            post = await s.get(PromoPost, post_id)
            if post is not None and post.status == "publishing":
                post.status = "failed"
                post.result = json.dumps({**json.loads(post.result or "{}"), "error": f"{type(e).__name__}: {e}"[:300]})
                await s.commit()


async def publish_now(s, app, post, resumed=False):
    """Sends a "publishing" post to its channels, one after the other. A channel already done is skipped; the ids a
    platform gave are saved at once; after a restart (`resumed`) a channel without any saved id is NOT sent again."""
    rev = await current_revision(s, post)
    ctx = Context(s, app, post, await public_secret(s), resumed)
    files = json.loads(rev.media) if rev is not None else []
    ok = rev is not None
    for ch in _live_channels(app, post):
        entry = ctx.state(ch.name)
        if _entry_done(entry):
            continue
        entry.pop("error", None)
        if resumed and not _has_progress(entry):
            await ctx.save(ch.name, {"error": "interrupted by a restart before the platform answered - check the "
                                              "account, then approve again"})
            ok = False
            continue
        try:
            await ctx.save(ch.name, entry)
            done = await ch.publish(ctx, post, rev, files)
            await ctx.save(ch.name, done)
        except Exception as e:                        # noqa: BLE001 - one platform failing doesn't stop the other
            log.exception("publishing promo post %s to %s failed", post.id, ch.name)
            ok = False
            # a platform's refusal in its own words (report #80); anything else with its type
            said = str(e) if isinstance(e, ChannelError) else f"{type(e).__name__}: {e}"
            await ctx.save(ch.name, {**ctx.state(ch.name), "error": said[:500]})
    online = [p for p in post.platforms.split(",") if p and _entry_done(ctx.state(p))]
    if ok:
        later = [p for p in post.platforms.split(",") if p and not _entry_done(ctx.state(p))]
        for p in later:                               # a platform without a channel (or for photos): by hand
            ctx.result[p] = {"manual": True}
        post.result = json.dumps(ctx.result)
        post.status = "manual" if later else "posted"
        if not later:
            post.posted_at = utcnow()
    elif online:
        # online on one platform at least (owner 2026-12-20: TikTok refused, Instagram took it): posted - its numbers
        # are collected; the other platform's error stays in the result (publish_error)
        post.result = json.dumps(ctx.result)
        post.status = "posted"
        post.posted_at = post.posted_at or utcnow()
    else:
        post.result = json.dumps(ctx.result)
        post.status = "failed"
    await s.commit()


# ---------------------------------------------------------------- the loop

async def current_revision(s, post):
    if not post.revision:
        return None
    return await s.scalar(select(PromoRevision).where(PromoRevision.post_id == post.id,
                                                      PromoRevision.number == post.revision,
                                                      PromoRevision.status == "ready"))


async def _queued_or_making(s, post_id):
    return await s.scalar(select(func.count()).select_from(PromoRevision).where(
        PromoRevision.post_id == post_id, PromoRevision.status.in_(("queued", "making")))) or 0


async def new_revision(s, post, feedback=""):
    last = await s.scalar(select(func.max(PromoRevision.number)).where(PromoRevision.post_id == post.id)) or 0
    s.add(PromoRevision(post_id=post.id, number=last + 1, feedback=feedback))
    post.status = "making"
    post.approved_at, post.approved_by = None, ""
    post.result = "{}"                                   # what an earlier revision sent doesn't count for this one


async def tick(s, app, now=None):
    """One round: the posts of the next days, dead worker jobs, the automatic second try, due posts, old files."""
    now = now or utcnow()
    await plan_ahead(s, now)
    # the worker stopped in the middle of a job
    for rev in await s.scalars(select(PromoRevision).where(
            PromoRevision.status == "making", PromoRevision.claimed_at < now - timedelta(hours=STALE_HOURS))):
        rev.status, rev.error, rev.finished_at = "failed", "the worker stopped (no answer for hours)", now
        await _after_failure(s, rev)
    # a failed revision tries again by itself, with its feedback (the job carries the error it ended with)
    for post in list(await s.scalars(select(PromoPost).where(PromoPost.status.in_(("failed", "review")),
                                                             PromoPost.auto_retries < AUTO_RETRIES,
                                                             PromoPost.slot_at > now))):
        last = await s.scalar(select(PromoRevision).where(PromoRevision.post_id == post.id)
                              .order_by(PromoRevision.number.desc()).limit(1))
        if (last is not None and last.status == "failed" and last.error != "skipped" and last.finished_at is not None
                and last.finished_at <= now - AUTO_RETRY_AFTER):
            post.auto_retries = (post.auto_retries or 0) + 1
            await new_revision(s, post, last.feedback)
    # nothing ready shortly before the slot: one more try
    for post in await s.scalars(select(PromoPost).where(
            PromoPost.status == "failed", PromoPost.revision == 0, PromoPost.retried.is_(False),
            PromoPost.slot_at > now, PromoPost.slot_at <= now + RETRY_BEFORE)):
        post.retried = True
        await new_revision(s, post, "")
    await s.commit()
    # publishing when the server stopped: pick it up again (tasks that are running are not touched)
    for post in list(await s.scalars(select(PromoPost).where(PromoPost.status == "publishing"))):
        if post.id not in app.promo_tasks:
            start_publish(app, post.id, resumed=True)
    for post in list(await s.scalars(select(PromoPost).where(PromoPost.status == "approved", PromoPost.slot_at <= now))):
        await publish(s, app, post)
        await s.commit()
    await purge(s, app.blobs, now)
    await s.commit()


async def _after_failure(s, rev):
    post = await s.get(PromoPost, rev.post_id)
    if post is not None and not await _queued_or_making(s, post.id):
        # an older ready revision stays the current one; without any the post failed
        post.status = "review" if post.revision else "failed"


async def purge(s, blobs, now):
    """Files of revisions nobody needs any more (the post is done)."""
    done = list(await s.scalars(select(PromoPost).where(PromoPost.status.in_(("posted", "skipped", "manual", "deleted")))))
    for post in done:
        since = post.posted_at or post.approved_at or post.slot_at
        for rev in await s.scalars(select(PromoRevision).where(PromoRevision.post_id == post.id,
                                                               PromoRevision.media != "[]")):
            keep = rev.number == post.revision and post.status not in ("skipped", "deleted")
            if since < now - timedelta(days=KEEP_DAYS if keep else PURGE_DAYS):
                await delete_files(blobs, rev)


async def delete_files(blobs, rev):
    for m in json.loads(rev.media or "[]"):
        for key in (m.get("key"), m.get("thumb"), m.get("plain"), m.get("preview")):
            if key:
                try:
                    await blobs.delete(key)
                except BlobUnavailable:
                    return
    rev.media = "[]"


async def run(app, db):
    """Background loop of the real server (and the e2e server): a round every TICK_SECONDS or when woken."""
    while True:
        try:
            async with db.session() as s:
                await tick(s, app)
            from . import promo_insights
            promo_insights.start_collect(app)          # the platforms' numbers: a task of its own, never waited for
        except Exception:
            log.exception("promo round failed")
        try:
            await asyncio.wait_for(app.promo_wake.wait(), TICK_SECONDS)
        except asyncio.TimeoutError:
            pass
        app.promo_wake.clear()


# ---------------------------------------------------------------- JSON

def media_json(rev, base):
    out = []
    for i, m in enumerate(json.loads(rev.media or "[]")):
        out.append(dict(kind=m.get("kind", "image"), width=m.get("width", 0), height=m.get("height", 0),
                        duration=m.get("duration", 0), url=f"{base}/{rev.id}/{i}",
                        preview=f"{base}/{rev.id}/{i}?v=preview" if m.get("preview") else None,
                        thumb=f"{base}/{rev.id}/{i}?thumb=1" if m.get("thumb") else f"{base}/{rev.id}/{i}"))
    return out


def revision_json(rev, base="/api/admin/promo/media"):
    return dict(id=rev.id, number=rev.number, status=rev.status, feedback=rev.feedback, progress=rev.progress,
                caption=rev.caption, hashtags=rev.hashtags, topic=rev.topic, look=rev.look, hook=rev.hook, notes=rev.notes,
                review=json.loads(rev.review or "{}"), error=rev.error, media=media_json(rev, base), sound=sound_of(rev),
                usage=json.loads(rev.usage or "{}") or None,
                created_at=iso(rev.created_at),
                finished_at=iso(rev.finished_at))


def post_usage(revs):
    """What all revisions of a post cost: tokens (exact) and the weekly-limit share (an estimate: each revision's
    weekly % at its end minus at its start - jobs running side by side and the owner's own Claude count in it)."""
    tokens, pct, known = 0, 0.0, False
    for r in revs:
        u = json.loads(r.usage or "{}")
        tokens += u.get("tokens", 0)
        a, b = u.get("week_start_pct"), u.get("week_pct")
        if a is not None and b is not None and b >= a:          # lower = the week reset meanwhile: unknown
            pct, known = pct + (b - a), True
    return dict(tokens=tokens, week_pct=round(pct, 1) if known else None) if tokens else None


def publish_error(post):
    """What the platforms said when publishing failed (a failed post with a revision, or a posted one that one platform
    refused), "platform: error" lines."""
    if post.status not in ("failed", "posted") or not post.revision:
        return ""
    return "; ".join(f"{k}: {v['error']}" for k, v in _result(post).items() if isinstance(v, dict) and v.get("error"))[:600]


async def post_json(s, post, revisions=False):
    revs = list(await s.scalars(select(PromoRevision).where(PromoRevision.post_id == post.id)
                                .order_by(PromoRevision.number.desc())))
    out = post_row(post, revs)
    if post.posted_at is not None:
        from . import promo_insights
        nums = await promo_insights.numbers(s, [post.id], comments=False)
        out["numbers"] = promo_insights.latest(nums.get(post.id))
    if revisions:
        out["revisions"] = [revision_json(r) for r in revs]
    return out


def post_row(post, revs):
    """A post as the lists show it, from its revisions (newest first)."""
    current = next((r for r in revs if r.number == post.revision and r.status == "ready"), None)
    working = next((r for r in revs if r.status in ("queued", "making")), None)
    return dict(id=post.id, kind=post.kind, slot_at=iso(post.slot_at), week=post.week, status=post.status,
                topic=post.topic, look=post.look, hook=post.hook, winner=post.winner,
                platforms=[p for p in post.platforms.split(",") if p],
                approved_at=iso(post.approved_at), approved_by=post.approved_by, posted_at=iso(post.posted_at),
                result=json.loads(post.result or "{}"), revisions_count=len(revs),
                current=revision_json(current) if current else None,
                working=revision_json(working) if working else None,
                failed=revs[0].error if revs and revs[0].status == "failed" else "",
                publish_error=publish_error(post),
                usage=post_usage(revs))


def worker_json(app):
    w = app.promo_worker
    seen = w.get("seen")
    online = seen is not None and (utcnow() - seen).total_seconds() < WORKER_SEEN
    return dict(online=online, seen=iso(seen), claude=bool(w.get("claude")) and online, busy=w.get("busy"),
                making=w.get("making") or [],
                version=w.get("version", ""), usage=w.get("usage"), paused=w.get("paused") if online else None,
                paused_until=w.get("paused_until"))


def clean_usage(value):
    """The worker's report of Claude's plan usage: {"session"|"weekly": {"pct", "resets_at"}} (anything else dropped)."""
    out = {}
    for k in ("session", "weekly"):
        x = (value or {}).get(k) if isinstance(value, dict) else None
        if isinstance(x, dict) and isinstance(x.get("pct"), (int, float)):
            out[k] = dict(pct=round(float(x["pct"]), 1), resets_at=str(x.get("resets_at") or "")[:40])
    return out or None


def clean_work_usage(value):
    """The worker's count of what a revision cost so far (cumulative): {"tokens", "models": {model: {"input", "output",
    "cache_read", "cache_write"}}, "steps": {step: tokens}, "week_start_pct", "week_pct"} - anything else dropped."""
    if not isinstance(value, dict):
        return {}

    def whole(x):
        try:
            return max(int(x), 0)
        except (TypeError, ValueError):
            return 0

    out = {"tokens": whole(value.get("tokens"))}
    models = {}
    for name, m in list((value.get("models") or {}).items() if isinstance(value.get("models"), dict) else [])[:12]:
        if isinstance(m, dict):
            models[str(name)[:60]] = {k: whole(m.get(k)) for k in ("input", "output", "cache_read", "cache_write")}
    out["models"] = models
    steps = value.get("steps") if isinstance(value.get("steps"), dict) else {}
    out["steps"] = {str(k)[:40]: whole(v) for k, v in list(steps.items())[:40]}
    for k in ("week_start_pct", "week_pct"):
        if isinstance(value.get(k), (int, float)) and not isinstance(value.get(k), bool):
            out[k] = round(float(value[k]), 1)
    return out


def apply_work_usage(rev, value):
    """Keep the worker's newest count - never a smaller one (a stale report arriving late, a restarted folder)."""
    new = clean_work_usage(value)
    if not new.get("tokens"):
        return
    old = json.loads(rev.usage or "{}")
    if new["tokens"] >= old.get("tokens", 0):
        if "week_start_pct" not in new and "week_start_pct" in old:
            new["week_start_pct"] = old["week_start_pct"]
        rev.usage = json.dumps(new)


def clean_sound(value):
    """meta.json's "sound": an Instagram library track (from the maker's sound search) the server attaches to the Reel
    when it publishes it - None when it isn't one. Links: Instagram's page of the sound + the maker's research."""
    if not isinstance(value, dict) or not re.fullmatch(r"\d{5,25}", str(value.get("audio_id") or "")):
        return None

    def volume(v, default):
        try:
            return min(max(int(v), 1), 100)
        except (TypeError, ValueError):
            return default
    sources = value.get("sources") if isinstance(value.get("sources"), list) else []
    return dict(audio_id=str(value["audio_id"]),
                type="music",
                title=str(value.get("title") or "")[:120], artist=str(value.get("artist") or "")[:120],
                link=sound_link(value["audio_id"]), why=str(value.get("why") or "").strip()[:500],
                sources=[str(x).strip()[:300] for x in sources if re.fullmatch(r"https?://\S+", str(x).strip())][:5],
                audio_volume=volume(value.get("audio_volume"), SOUND_VOLUME),
                video_volume=volume(value.get("video_volume"), 100))


def job_key(worker_token, rev_id):
    """A maker's key for its own requests (knowledge, platform reads, sound search): the worker derives it from its
    token, the maker gets only this; valid while the revision is being made."""
    return hmac.new(worker_token.encode(), f"job:{rev_id}".encode(), "sha256").hexdigest()


def sound_of(rev):
    return json.loads(rev.sound) if rev is not None and rev.sound else None


def clean_review(value):
    """The worker's review summary: {"open": [str], "minor": [str], "rounds": int} (anything else dropped)."""
    if not isinstance(value, dict):
        return {}
    out = {}
    for k in ("open", "minor"):
        items = [str(x).strip()[:MAX_REVIEW_TEXT] for x in value.get(k) or [] if isinstance(x, (str, int, float))]
        if items := [x for x in items if x][:MAX_REVIEW_ITEMS]:
            out[k] = items
    try:
        out["rounds"] = min(max(int(value.get("rounds") or 0), 0), 9)
    except (TypeError, ValueError):
        out["rounds"] = 0
    return out


def channels_json(app):
    return {name: dict(connected=ch.enabled) for name, ch in app.promo_channels.items()}


# ---------------------------------------------------------------- serving files (Range for the video player)

async def serve(blobs, key, content_type=None):
    headers = {"Cache-Control": "private, max-age=3600", "Accept-Ranges": "bytes"}
    rng = request.headers.get("Range", "")
    try:
        st = await blobs.stat(key)
        if st is None:
            return Response(status=404)
        size, ctype = st
        ctype = content_type or ctype
        if rng.startswith("bytes="):
            start_s, _, end_s = rng[6:].split(",")[0].partition("-")
            try:
                if start_s:
                    start = int(start_s)
                    end = min(int(end_s), size - 1) if end_s else size - 1
                else:
                    start, end = max(0, size - int(end_s)), size - 1
            except ValueError:
                return Response(status=416, headers={"Content-Range": f"bytes */{size}"})
            if start >= size or start > end:
                return Response(status=416, headers={"Content-Range": f"bytes */{size}"})
            data = await blobs.read(key, start, end - start + 1)
            if data is None:
                return Response(status=404)
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            return Response(data, status=206, content_type=ctype, headers=headers)
        obj = await blobs.get(key)
    except BlobUnavailable:
        return Response(status=503)
    if obj is None:
        return Response(status=404)
    return Response(obj[0], content_type=ctype, headers=headers)


# ---------------------------------------------------------------- routes

def register(app, db, admin_only, api_error):
    app.promo_worker = {}
    app.promo_wake = asyncio.Event()
    app.promo_tasks = {}                                 # post id -> its running publishing task
    app.promo_lock = asyncio.Lock()                      # token refreshes of the platforms take turns
    if not hasattr(app, "promo_channels"):
        app.promo_channels = default_channels()
    worker_token = os.environ.get("PROMO_WORKER_TOKEN", "")

    async def get_post(post_id):
        post = await g.s.get(PromoPost, post_id)
        if post is None:
            raise api_error("Nicht gefunden", "Not found", 404)
        return post

    def wake():
        app.promo_wake.set()

    # ---- admin app

    @app.get("/api/admin/promo")
    @admin_only
    async def admin_promo():
        """?group=review|making|planned|posted (default review), paged; counts per group, the worker, the channels,
        the settings."""
        group = request.args.get("group", "review")
        if group not in GROUPS:
            raise api_error("Liste unbekannt", "Unknown list")
        from .posts import page_args
        offset, limit = page_args()
        order = PromoPost.slot_at.desc() if group in ORDER_DESC else PromoPost.slot_at.asc()
        rows = list(await g.s.scalars(select(PromoPost).where(in_group(group)).order_by(order, PromoPost.id)
                                      .offset(offset).limit(limit)))
        counts = {k: await g.s.scalar(select(func.count()).select_from(PromoPost).where(in_group(k))) for k in GROUPS}
        return jsonify(posts=[await post_json(g.s, p) for p in rows],
                       counts=counts,
                       worker=worker_json(app), channels=channels_json(app), settings=await settings(g.s))

    @app.get("/api/admin/promo/calendar")
    @admin_only
    async def admin_promo_calendar():
        """?from=&to= (ISO times, at most CALENDAR_DAYS apart): every post in [from, to) but the deleted ones, and
        `slots` = the times plan_ahead will still make a post for (`plans_at`: when) - none while the automation is off."""
        try:
            start, end = (datetime.fromisoformat(request.args[k].replace("Z", "+00:00")).astimezone(timezone.utc)
                          .replace(tzinfo=None) for k in ("from", "to"))
        except (KeyError, ValueError):
            raise api_error("Zeitraum ungültig", "Invalid range")
        if not timedelta(0) < end - start <= timedelta(days=CALENDAR_DAYS):
            raise api_error("Zeitraum ungültig", "Invalid range")
        posts = list(await g.s.scalars(select(PromoPost).where(PromoPost.slot_at >= start, PromoPost.slot_at < end,
                                                               PromoPost.status != "deleted")
                                       .order_by(PromoPost.slot_at, PromoPost.id)))
        revs = {}
        for r in await g.s.scalars(select(PromoRevision).where(PromoRevision.post_id.in_([p.id for p in posts]))
                                   .order_by(PromoRevision.number.desc())):
            revs.setdefault(r.post_id, []).append(r)
        cfg, now = await settings(g.s), utcnow()
        later = []
        if cfg["on"] and end > now:
            first = max(start - timedelta(seconds=1), now)
            slots = [(x["day"], x["time"], x["kind"]) for x in cfg["slots"]]
            later = [dict(slot_at=iso(at), kind=kind, plans_at=iso(max(at - PLAN_AHEAD, now)))
                     for at, kind in free_slots(slots, await slots_near(g.s, first, end), first, end) if at < end]
        return jsonify(posts=[post_row(p, revs.get(p.id, [])) for p in posts], slots=later)

    @app.get("/api/admin/promo/<int:post_id>")
    @admin_only
    async def admin_promo_post(post_id):
        return jsonify(post=await post_json(g.s, await get_post(post_id), revisions=True))

    @app.post("/api/admin/promo/<int:post_id>/approve")
    @admin_only
    async def admin_promo_approve(post_id):
        """{"now": true}: published at once (the slot moves to now); else at its slot (at once if it passed)."""
        post = await get_post(post_id)
        data = await request.get_json(force=True, silent=True) or {}
        # failed with a ready revision = its publishing failed: approving again tries again
        if post.status not in ("review", "failed", "manual", "approved") or await current_revision(g.s, post) is None:
            raise api_error("Nichts Fertiges zum Freigeben", "Nothing ready to approve", 409)
        if data.get("now"):
            post.slot_at = utcnow()
        post.status, post.approved_at, post.approved_by = "approved", utcnow(), g.user.username
        post.result = json.dumps({k: v for k, v in _result(post).items() if isinstance(v, dict) and not v.get("manual")})
        if post.slot_at <= utcnow():
            await publish(g.s, app, post)
        return jsonify(post=await post_json(g.s, post, revisions=True))

    @app.post("/api/admin/promo/<int:post_id>/unapprove")
    @admin_only
    async def admin_promo_unapprove(post_id):
        post = await get_post(post_id)
        if post.status != "approved":
            raise api_error("Nicht freigegeben", "Not approved", 409)
        post.status, post.approved_at, post.approved_by = "review", None, ""
        return jsonify(post=await post_json(g.s, post, revisions=True))

    @app.post("/api/admin/promo/<int:post_id>/revise")
    @admin_only
    async def admin_promo_revise(post_id):
        """{"feedback": "..."}: a new revision with that feedback; "fresh": true = something entirely different."""
        post = await get_post(post_id)
        data = await request.get_json(force=True, silent=True) or {}
        feedback = str(data.get("feedback") or "").strip()[:2000]
        if data.get("fresh"):
            feedback = ("Make something entirely new: another topic and another look. " + feedback).strip()
        if not feedback:
            raise api_error("Was soll anders werden?", "What should change?")
        if post.status in ("publishing", "posted"):
            raise api_error("Schon gepostet", "Already posted", 409)
        if await _queued_or_making(g.s, post.id):
            raise api_error("Wird gerade gemacht", "Being made right now", 409)
        await new_revision(g.s, post, feedback)
        post.auto_retries = 0                      # the admin's own change: the automatic tries start over
        wake()
        return jsonify(post=await post_json(g.s, post, revisions=True))

    @app.post("/api/admin/promo/<int:post_id>/retry")
    @admin_only
    async def admin_promo_retry(post_id):
        """The latest revision failed (an outage, Claude's limit, a crash): the same job again, with its feedback."""
        post = await get_post(post_id)
        if post.status in ("publishing", "posted", "skipped"):
            raise api_error("Nicht mehr möglich", "Not possible any more", 409)
        if await _queued_or_making(g.s, post.id):
            raise api_error("Wird gerade gemacht", "Being made right now", 409)
        last = await g.s.scalar(select(PromoRevision).where(PromoRevision.post_id == post.id)
                                .order_by(PromoRevision.number.desc()).limit(1))
        if last is None or last.status != "failed":
            raise api_error("Nichts zu wiederholen", "Nothing to try again", 409)
        await new_revision(g.s, post, last.feedback)
        post.auto_retries = 0
        wake()
        return jsonify(post=await post_json(g.s, post, revisions=True))

    @app.put("/api/admin/promo/<int:post_id>")
    @admin_only
    async def admin_promo_edit(post_id):
        """{"caption", "hashtags", "slot_at" (ISO, UTC), "platforms": [...]}: the caption / hashtags of the current
        revision changed by hand; slot and platforms of the post."""
        post = await get_post(post_id)
        data = await request.get_json(force=True, silent=True) or {}
        if post.status in ("publishing", "posted"):
            raise api_error("Schon gepostet", "Already posted", 409)
        rev = await current_revision(g.s, post)
        if "caption" in data or "hashtags" in data:
            if rev is None:
                raise api_error("Noch nichts fertig", "Nothing ready yet", 409)
            if "caption" in data:
                rev.caption = str(data["caption"] or "")[:MAX_CAPTION]
            if "hashtags" in data:
                rev.hashtags = clean_hashtags(data["hashtags"], api_error)
        if "slot_at" in data:
            try:
                at = datetime.fromisoformat(str(data["slot_at"]).replace("Z", "+00:00"))
            except ValueError:
                raise api_error("Zeit ungültig", "Invalid time")
            post.slot_at = at.astimezone(timezone.utc).replace(tzinfo=None) if at.tzinfo else at
            post.week = week_of(post.slot_at)
        if "platforms" in data:
            ps = [p for p in data["platforms"] or [] if p in PLATFORMS]
            if not ps:
                raise api_error("Mindestens eine Plattform", "At least one platform")
            post.platforms = ",".join(dict.fromkeys(ps))
        return jsonify(post=await post_json(g.s, post, revisions=True))

    @app.post("/api/admin/promo/<int:post_id>/posted")
    @admin_only
    async def admin_promo_posted(post_id):
        """Posted by hand (no channel connected)."""
        post = await get_post(post_id)
        if post.status not in ("manual", "approved", "failed", "review"):
            raise api_error("Nicht möglich", "Not possible", 409)
        if await current_revision(g.s, post) is None:
            raise api_error("Noch nichts fertig", "Nothing ready yet", 409)
        post.status, post.posted_at = "posted", utcnow()
        post.result = json.dumps({"manual": {"by": g.user.username}})
        return jsonify(post=await post_json(g.s, post, revisions=True))

    @app.post("/api/admin/promo/<int:post_id>/skip")
    @admin_only
    async def admin_promo_skip(post_id):
        post = await get_post(post_id)
        if post.status in ("publishing", "posted"):
            raise api_error("Schon gepostet", "Already posted", 409)
        post.status = "skipped"
        for rev in await g.s.scalars(select(PromoRevision).where(PromoRevision.post_id == post.id,
                                                                 PromoRevision.status == "queued")):
            rev.status, rev.error = "failed", "skipped"
        return jsonify(post=await post_json(g.s, post, revisions=True))

    @app.post("/api/admin/promo/<int:post_id>/deleted")
    @admin_only
    async def admin_promo_deleted(post_id):
        """A posted post the admin deleted by hand on Instagram / TikTok (the APIs can't): it leaves every list."""
        post = await get_post(post_id)
        if post.status != "posted":
            raise api_error("Nur gepostete Posts", "Only posted posts", 409)
        post.status, post.winner = "deleted", False
        return jsonify(post=await post_json(g.s, post, revisions=True))

    @app.post("/api/admin/promo/<int:post_id>/winner")
    @admin_only
    async def admin_promo_winner(post_id):
        """{"winner": bool}: a posted post that did well - the worker varies its hook (at most once a week)."""
        post = await get_post(post_id)
        if post.status != "posted":
            raise api_error("Nur gepostete Posts", "Only posted posts", 409)
        post.winner = bool((await request.get_json(force=True, silent=True) or {}).get("winner"))
        return jsonify(post=await post_json(g.s, post, revisions=True))

    @app.get("/api/admin/promo/media/<int:rev_id>/<int:index>")
    @admin_only
    async def admin_promo_media(rev_id, index):
        rev = await g.s.get(PromoRevision, rev_id)
        media = json.loads(rev.media or "[]") if rev else []
        if not 0 <= index < len(media):
            return Response(status=404)
        m = media[index]
        key = m.get("thumb") if request.args.get("thumb") and m.get("thumb") else m["key"]
        if request.args.get("v") in ("plain", "preview") and m.get(request.args["v"]):   # Instagram's version
            key = m[request.args["v"]]
        return await serve(app.blobs, key)

    @app.get("/api/promo-public/<int:rev_id>/<int:index>/<sig>.<ext>")
    async def promo_public_media(rev_id, index, sig, ext):
        """A file of a revision for the platforms to fetch (Instagram wants a URL): signed with HMAC over "rev:i", any
        other signature is a plain 404. Slides become JPEG here, per request - nothing extra goes into the store."""
        async with db.session() as s:
            secret = await public_secret(s)
            if not hmac.compare_digest(sig, sign(secret, rev_id, index)) or ext not in ("jpg", "mp4"):
                return Response(status=404)
            rev = await s.get(PromoRevision, rev_id)
        media = json.loads(rev.media or "[]") if rev else []
        if not 0 <= index < len(media):
            return Response(status=404)
        m = media[index]
        if ext == "mp4":                                 # ?plain=1: the version without our music (an Instagram sound)
            key = m.get("plain") if request.args.get("plain") and m.get("plain") else m["key"]
            return await serve(app.blobs, key, "video/mp4") if m.get("kind") == "video" else Response(status=404)
        if m.get("kind", "image") != "image":
            return Response(status=404)
        try:
            obj = await app.blobs.get(m["key"])
        except BlobUnavailable:
            return Response(status=503)
        if obj is None:
            return Response(status=404)
        try:
            jpg = await asyncio.to_thread(instagram_jpeg, obj[0])
        except Exception:                                # noqa: BLE001 - not a picture
            return Response(status=404)
        memory = MemoryStore()
        await memory.put("jpg", jpg, "image/jpeg")
        return await serve(memory, "jpg", "image/jpeg")

    @app.get("/api/admin/promo/settings")
    @admin_only
    async def admin_promo_settings():
        return jsonify(settings=await settings(g.s), worker=worker_json(app), channels=channels_json(app))

    @app.put("/api/admin/promo/settings")
    @admin_only
    async def admin_promo_save_settings():
        data = await request.get_json(force=True, silent=True) or {}
        out = await save_settings(g.s, data, api_error)
        wake()
        return jsonify(settings=out, worker=worker_json(app), channels=channels_json(app))

    @app.post("/api/admin/promo/batch")
    @admin_only
    async def admin_promo_batch():
        """{"days": 1..14 (default 2)}: the posts of that many days ahead now (slots without a post yet), also while
        the automation is off."""
        data = await request.get_json(force=True, silent=True) or {}
        try:
            days = min(max(int(data.get("days") or 2), 1), 14)
        except (TypeError, ValueError):
            days = 2
        made = await plan_ahead(g.s, ahead=timedelta(days=days), force=True)
        wake()
        return jsonify(made=len(made))

    # ---- the promo worker (its own container on the server)

    def worker_only(view):
        @functools.wraps(view)
        async def wrapper(*args, **kwargs):
            token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            # never through nginx (it sets X-Real-IP): only from the containers next to the app
            if not worker_token or request.headers.get("X-Real-IP") or not hmac.compare_digest(token, worker_token):
                return Response(status=404)
            async with db.session() as s:
                g.s = s
                result = await view(*args, **kwargs)
                await s.commit()
                return result
        return wrapper

    def job_only(view):
        """A maker's own requests: its revision's `job_key`, only while that revision is being made, never through
        nginx."""
        @functools.wraps(view)
        async def wrapper(rev_id, *args, **kwargs):
            key = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            if not worker_token or request.headers.get("X-Real-IP") or not hmac.compare_digest(key, job_key(worker_token, rev_id)):
                return Response(status=404)
            async with db.session() as s:
                rev = await s.get(PromoRevision, rev_id)
                if rev is None or rev.status != "making":
                    return Response(status=404)
                g.s = s
                result = await view(rev_id, *args, **kwargs)
                await s.commit()                         # a rotated platform token
                return result
        return wrapper

    from . import promo_insights
    promo_insights.register(app, db, job_only)

    async def get_revision(rev_id):
        rev = await g.s.get(PromoRevision, rev_id)
        if rev is None or rev.status != "making":
            raise api_error("Kein laufender Auftrag", "No running job", 409)
        return rev

    @app.post("/api/promo-worker/next")
    @worker_only
    async def worker_next():
        """{"claude": bool, "version"}: the worker is alive; answers the next job ({"job": null} = nothing to do).
        The nearest slot first, the admin's feedback first among equal slots (since 2026-12-16: a revision of next
        week's post waits behind tomorrow's posts). "take" (default: "claude") = it wants a job now,
        "max" (default 1) = how many it makes at once (worker 2 makes two posts at the same time)."""
        data = await request.get_json(force=True, silent=True) or {}
        app.promo_worker.update(seen=utcnow(), claude=bool(data.get("claude")), version=str(data.get("version", ""))[:40])
        if "usage" in data:
            app.promo_worker["usage"] = clean_usage(data.get("usage"))
        app.promo_worker["paused_until"] = str(data.get("paused_until") or "")[:40] or None
        making = list(await g.s.scalars(select(PromoRevision).where(PromoRevision.status == "making")
                                        .order_by(PromoRevision.id)))
        app.promo_worker["busy"] = making[0].id if making else None
        app.promo_worker["making"] = [r.id for r in making]
        for r in making:
            r.claimed_at = utcnow()            # the (only) worker is alive and on them: not dead jobs
        try:
            most = min(max(int(data.get("max") or 1), 1), 4)
        except (TypeError, ValueError):
            most = 1
        cfg = await settings(g.s)
        if not cfg["work"]:
            app.promo_worker["paused"] = "off"                # the admin's switch: nothing runs, a running job waits
        elif app.promo_worker["paused_until"]:
            app.promo_worker["paused"] = "limit_hit"          # Claude said "limit reached": until the reset
        else:
            app.promo_worker["paused"] = None
        paused = app.promo_worker["paused"]
        if len(making) >= most or not data.get("take", data.get("claude")) or paused:
            return jsonify(job=None, paused=paused)
        row = (await g.s.execute(
            select(PromoRevision, PromoPost).join(PromoPost, PromoPost.id == PromoRevision.post_id)
            .where(PromoRevision.status == "queued", PromoPost.status == "making")
            .order_by(PromoPost.slot_at.asc(), (PromoRevision.feedback == "").asc(), PromoRevision.id.asc())
            .limit(1))).first()
        if row is None:
            return jsonify(job=None, paused=None)
        rev, post = row
        rev.status, rev.claimed_at, rev.progress = "making", utcnow(), "started"
        app.promo_worker["busy"] = rev.id
        previous = await current_revision(g.s, post)
        before = await g.s.scalar(select(PromoRevision).where(PromoRevision.post_id == post.id,
                                                              PromoRevision.number < rev.number)
                                  .order_by(PromoRevision.number.desc()).limit(1))
        # the attempt before failed: the worker hears why (an automatic retry shouldn't run into the same wall)
        failed = before is not None and before.status == "failed" and before.error != "skipped"
        last_error = before.error[:1000] if failed else ""
        return jsonify(paused=None, job=dict(
            revision_id=rev.id, number=rev.number, feedback=rev.feedback, lang=cfg["lang"], last_error=last_error,
            key=job_key(worker_token, rev.id),
            post=dict(id=post.id, kind=post.kind, slot_at=iso(post.slot_at), slides=SLIDES,
                      platforms=[p for p in post.platforms.split(",") if p]),
            previous=dict(number=previous.number, caption=previous.caption, hashtags=previous.hashtags,
                          topic=previous.topic, look=previous.look, hook=previous.hook,
                          notes=previous.notes, sound=sound_of(previous)) if previous else None))

    app.promo_sound_calls = {}

    @app.post("/api/promo-worker/revisions/<int:rev_id>/sounds")
    @job_only
    async def worker_sounds(rev_id):
        """The maker's search for an Instagram library track (tools/sounds.py): {"q"?: words} -> {"sounds": [{"audio_id",
        "type", "title", "artist", "duration", "link", "preview"}]} (trending ones without "q"; only tracks with a file:
        the maker cuts to it, the admin hears it) or {"error"}; MAX_SOUND_CALLS per revision."""
        data = await request.get_json(force=True, silent=True) or {}
        ch = app.promo_channels.get("instagram")
        if ch is None or not ch.enabled or not hasattr(ch, "sounds"):
            return jsonify(error="instagram is not connected")
        n = app.promo_sound_calls.get(rev_id, 0)
        if n >= MAX_SOUND_CALLS:
            return jsonify(error=f"at most {MAX_SOUND_CALLS} searches per post")
        app.promo_sound_calls[rev_id] = n + 1
        try:
            found = await ch.sounds(Context(g.s, app, PromoPost(result="{}"), ""), "music", str(data.get("q") or "").strip())
        except ChannelError as e:
            return jsonify(error=str(e)[:1000])
        return jsonify(sounds=[x for x in found if x.get("preview")])

    @app.post("/api/promo-worker/revisions/<int:rev_id>/progress")
    @worker_only
    async def worker_progress(rev_id):
        rev = await get_revision(rev_id)
        data = await request.get_json(force=True, silent=True) or {}
        rev.progress = str(data.get("text", ""))[:200]
        apply_work_usage(rev, data.get("usage"))
        app.promo_worker["seen"] = utcnow()
        return jsonify(ok=True)

    @app.post("/api/promo-worker/revisions/<int:rev_id>/requeue")
    @worker_only
    async def worker_requeue(rev_id):
        """{"reason"}: the worker stopped this job without it being anyone's fault (the server ran short of memory /
        CPU): back into the queue, nothing failed."""
        rev = await get_revision(rev_id)
        data = await request.get_json(force=True, silent=True) or {}
        reason = str(data.get("reason", ""))[:200]
        apply_work_usage(rev, data.get("usage"))
        rev.status, rev.claimed_at, rev.progress = "queued", None, reason
        app.promo_worker["busy"] = None
        return jsonify(ok=True)

    @app.post("/api/promo-worker/reset")
    @worker_only
    async def worker_reset():
        """The worker (re)started: a job it had claimed died with it - back into the queue (there is one worker)."""
        n = 0
        for rev in await g.s.scalars(select(PromoRevision).where(PromoRevision.status == "making")):
            rev.status, rev.claimed_at, rev.progress = "queued", None, "the worker restarted"
            n += 1
        app.promo_worker["busy"] = None
        return jsonify(requeued=n)

    @app.post("/api/promo-worker/revisions/<int:rev_id>/fail")
    @worker_only
    async def worker_fail(rev_id):
        rev = await get_revision(rev_id)
        rev.status, rev.finished_at = "failed", utcnow()
        data = await request.get_json(force=True, silent=True) or {}
        rev.error = str(data.get("error", "") or "failed")[:2000]
        apply_work_usage(rev, data.get("usage"))
        await _after_failure(g.s, rev)
        app.promo_worker["busy"] = None
        return jsonify(ok=True)

    @app.post("/api/promo-worker/revisions/<int:rev_id>/done")
    @worker_only
    async def worker_done(rev_id):
        """multipart: "meta" = JSON {"caption", "hashtags": [...], "topic", "look", "hook", "notes", "idea" (the id
        of the idea it used, optional), "review": {"open", "minor", "rounds"} (optional), "media": [{"width",
        "height", "duration"}]}, files "file0".."fileN" (+ "thumb0".. for a video's still)."""
        rev = await get_revision(rev_id)
        post = await g.s.get(PromoPost, rev.post_id)
        form, files = await request.form, await request.files
        try:
            meta = json.loads(form.get("meta") or "{}")
        except ValueError:
            raise api_error("meta: kein JSON", "meta: not JSON")
        if post.kind == "any":                                       # the maker picked the format
            if meta.get("kind") not in KINDS:
                raise api_error("kind: video oder carousel", "kind: video or carousel")
            post.kind = meta["kind"]
        want = 1 if post.kind == "video" else SLIDES
        uploads = [files.get(f"file{i}") for i in range(want)]
        if any(f is None for f in uploads) or files.get(f"file{want}") is not None:
            raise api_error(f"{want} Datei(en) erwartet", f"{want} file(s) expected")
        sound, plain = None, files.get("plain0")
        if meta.get("sound"):
            sound = clean_sound(meta["sound"])
            if sound is None:
                raise api_error("sound: audio_id fehlt oder ungültig", "sound: audio_id missing or invalid")
            if post.kind != "video":
                raise api_error("Ein Sound nur für Videos", "A sound only for videos")
            if plain is None or plain.mimetype != "video/mp4":
                raise api_error("Sound: plain0 fehlt (das Video ohne unsere Musik, MP4)",
                                "Sound: plain0 missing (the video without our music, MP4)")
        preview = files.get("preview0") if sound is not None else None
        if preview is not None and preview.mimetype != "video/mp4":
            raise api_error("preview0: MP4", "preview0: MP4")
        caption = str(meta.get("caption") or "").strip()
        if not caption or len(caption) > MAX_CAPTION:
            raise api_error("Caption fehlt oder zu lang", "Caption missing or too long")
        hashtags = clean_hashtags(meta.get("hashtags") or [], api_error)
        info = meta.get("media") or []
        stored = []
        for i, f in enumerate(uploads):
            data = f.read()
            if post.kind == "video":
                if f.mimetype != "video/mp4" or len(data) > MAX_VIDEO:
                    raise api_error("Video: MP4 bis 150 MB", "Video: MP4 up to 150 MB")
                ext, kind = "mp4", "video"
            else:
                if f.mimetype not in ("image/jpeg", "image/png") or len(data) > MAX_IMAGE:
                    raise api_error("Slide: JPEG/PNG bis 15 MB", "Slide: JPEG/PNG up to 15 MB")
                ext, kind = ("jpg" if f.mimetype == "image/jpeg" else "png"), "image"
            key = f"{PREFIX}{post.id}/r{rev.number}/{i}.{ext}"
            await app.blobs.put(key, data, f.mimetype)
            item = dict(key=key, kind=kind)
            x = info[i] if i < len(info) and isinstance(info[i], dict) else {}
            for field in ("width", "height"):
                item[field] = int(x.get(field) or 0)
            item["duration"] = round(float(x.get("duration") or 0), 2)
            thumb = files.get(f"thumb{i}")
            if thumb is not None and thumb.mimetype in ("image/jpeg", "image/png"):
                tkey = f"{PREFIX}{post.id}/r{rev.number}/{i}_thumb.jpg"
                await app.blobs.put(tkey, thumb.read(), thumb.mimetype)
                item["thumb"] = tkey
            if sound is not None and i == 0:
                data = plain.read()
                if len(data) > MAX_VIDEO:
                    raise api_error("Video: MP4 bis 150 MB", "Video: MP4 up to 150 MB")
                item["plain"] = f"{PREFIX}{post.id}/r{rev.number}/{i}_plain.mp4"
                await app.blobs.put(item["plain"], data, "video/mp4")
                if preview is not None:                 # the admin hears what Instagram will play
                    item["preview"] = f"{PREFIX}{post.id}/r{rev.number}/{i}_preview.mp4"
                    await app.blobs.put(item["preview"], preview.read(), "video/mp4")
            stored.append(item)
        rev.media = json.dumps(stored)
        rev.caption, rev.hashtags = caption, hashtags
        rev.topic, rev.look = str(meta.get("topic") or "")[:160], str(meta.get("look") or "")[:160]
        rev.hook = str(meta.get("hook") or "")[:200]
        rev.notes = str(meta.get("notes") or "")[:2000]
        rev.review = json.dumps(clean_review(meta.get("review")))
        rev.sound = json.dumps(sound) if sound else ""
        apply_work_usage(rev, meta.get("usage"))
        rev.status, rev.finished_at, rev.progress = "ready", utcnow(), ""
        if post.status in ("making", "review", "failed"):          # skipped meanwhile: stays skipped
            post.revision, post.topic, post.look, post.hook = rev.number, rev.topic, rev.look, rev.hook
            post.status = "review"
        post.auto_retries = 0
        app.promo_worker["busy"] = None
        return jsonify(ok=True)


def clean_hashtags(value, api_error):
    items = value.split() if isinstance(value, str) else list(value or [])
    tags = []
    for t in items:
        t = "#" + str(t).strip().lstrip("#")
        if not re.fullmatch(r"#\w{1,60}", t):
            raise api_error(f"Hashtag ungültig: {t}", f"Invalid hashtag: {t}")
        if t.lower() not in (x.lower() for x in tags):
            tags.append(t)
    if len(tags) > MAX_HASHTAGS:
        raise api_error(f"Höchstens {MAX_HASHTAGS} Hashtags", f"At most {MAX_HASHTAGS} hashtags")
    return " ".join(tags)

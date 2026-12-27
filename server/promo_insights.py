"""What our promo posts did on the platforms, and everything the makers may know about our posts (owner's wish
2026-12-15: "a factory for viral posts" - every agent reads the whole pipeline and every number itself, no playbook,
no analyst in between).

- Numbers: `collect` (a task of its own, started by promo.run - never inside a request or the publishing round) asks
  every platform a posted post went to for its numbers `STAGES` after posting (channels' `insights`,
  promo_channels.py) -> PromoMetric. A platform that can't tell is stored as "private" (TikTok posts are SELF_ONLY
  until TikTok audits the app) or "unavailable" (no id, no video.list permission, channel off) and asked again at the
  next stage; one that didn't answer is tried again (RETRY_AFTER, MAX_TRIES). One platform failing never holds up the
  other. A stage missed by more than the gap to the next one is skipped (the next one covers it).
- Knowledge: a running maker (key: promo.job_key, only while its revision is being made, never through nginx) gets
  `kb` - a fresh SQLite file of every post, revision, number, comment, website visit / Play tap and signup per day
  (`kb_export`; the `about` table explains every column; no secrets, no player's data) - any revision's files
  (`files/<rev>/<i>`) and its own read-only line to the platforms (`api`, the server's tokens, MAX_API_CALLS per
  revision). The worker keeps the makers' sessions and frames of every post in its own volume (promotion/worker).
"""
import asyncio
import json
import logging
import sqlite3
from datetime import timedelta

from quart import Response, g, jsonify, request
from sqlalchemy import select

from . import promo
from .db import PromoMetric, PromoPost, PromoRevision, User, WebEvent, utcnow
from .promo_channels import ChannelError, InsightsUnavailable

log = logging.getLogger(__name__)

STAGES = (("1d", timedelta(days=1)), ("3d", timedelta(days=3)), ("7d", timedelta(days=7)))
LOOK_BACK = timedelta(days=8)           # posts older than this get no more numbers
RETRY_AFTER = timedelta(hours=1)
MAX_TRIES = 6
PER_ROUND = 6                           # numbers asked for per collecting round
COLLECT_EVERY = 300                     # seconds between collecting rounds
MAX_API_CALLS = 80                      # a maker's own platform requests per revision
TEST_TOPIC = "TEST"                     # throwaway test posts ("TEST video") get no numbers
METRICS = ("views", "reach", "likes", "comments", "shares", "saved", "reposts", "total_interactions",
           "ig_reels_avg_watch_time", "ig_reels_video_view_total_time", "reels_skip_rate", "follows", "profile_visits",
           "view_count", "like_count", "comment_count", "share_count")


def counts(post):
    return not (post.topic or "").startswith(TEST_TOPIC)


# ---------------------------------------------------------------- numbers

def stage_due(posted_at, now):
    """The stage to take now: the latest one whose time has come, unless the next one's time has come too."""
    due = None
    for i, (name, delay) in enumerate(STAGES):
        nxt = STAGES[i + 1][1] if i + 1 < len(STAGES) else None
        if posted_at + delay <= now and (nxt is None or now < posted_at + nxt):
            due = name
    return due


def start_collect(app):
    """One collecting task at a time, at most every COLLECT_EVERY seconds (called by promo.run's loop)."""
    task = getattr(app, "promo_collect_task", None)
    last = getattr(app, "promo_collected", None)
    now = utcnow()
    if (task is not None and not task.done()) or (last and (now - last).total_seconds() < COLLECT_EVERY):
        return
    import asyncio
    app.promo_collected = now
    app.promo_collect_task = asyncio.get_running_loop().create_task(_collect_safely(app))


async def _collect_safely(app):
    try:
        await collect(app)
    except Exception:                       # noqa: BLE001 - numbers must never stop the promo loop
        log.exception("collecting promo numbers failed")


async def collect(app, now=None):
    """One round: the numbers that are due (PER_ROUND at most), each in its own short session."""
    now = now or utcnow()
    async with app.db.session() as s:
        posts = list(await s.scalars(select(PromoPost).where(PromoPost.status == "posted",
                                                             PromoPost.posted_at.is_not(None),
                                                             PromoPost.posted_at > now - LOOK_BACK)))
        rows = {(m.post_id, m.platform, m.stage): m for m in await s.scalars(
            select(PromoMetric).where(PromoMetric.post_id.in_([p.id for p in posts])))} if posts else {}
    todo = []
    for post in filter(counts, posts):
        stage = stage_due(post.posted_at, now)
        if stage is None:
            continue
        for platform in [p for p in post.platforms.split(",") if p]:
            row = rows.get((post.id, platform, stage))
            if row is None or (row.status == "error" and row.tries < MAX_TRIES and (row.next_try or now) <= now):
                todo.append((post.id, platform, stage))
    for post_id, platform, stage in todo[:PER_ROUND]:
        await snapshot(app, post_id, platform, stage, now)
    return len(todo[:PER_ROUND])


async def snapshot(app, post_id, platform, stage, now=None):
    """Ask one platform for one post's numbers and store the answer (or why there is none)."""
    now = now or utcnow()
    async with app.db.session() as s:
        post = await s.get(PromoPost, post_id)
        row = await s.scalar(select(PromoMetric).where(PromoMetric.post_id == post_id, PromoMetric.platform == platform,
                                                       PromoMetric.stage == stage))
        if row is None:
            row = PromoMetric(post_id=post_id, platform=platform, stage=stage, tries=0)
        ch = app.promo_channels.get(platform)
        entry = promo._result(post).get(platform)
        try:
            if ch is None or not ch.enabled:
                raise InsightsUnavailable("unavailable", f"{platform} isn't connected")
            if not isinstance(entry, dict) or entry.get("manual") or not entry.get("id"):
                raise InsightsUnavailable("unavailable", "posted by hand: no id to ask for")
            data = await ch.insights(promo.Context(s, app, post, ""), post, entry)
            row.status, row.error, row.data, row.next_try = "ok", "", json.dumps(data)[:60000], None
        except InsightsUnavailable as e:
            row.status, row.error, row.data, row.next_try = e.status, str(e)[:300], "{}", None
        except Exception as e:              # noqa: BLE001 - the platform didn't answer: again later
            log.warning("promo numbers of post %s on %s: %s", post_id, platform, e)
            row.status, row.error = "error", f"{type(e).__name__}: {e}"[:300]
            row.tries = (row.tries or 0) + 1
            row.next_try = now + RETRY_AFTER
        row.taken_at = utcnow()
        s.add(row)
        await s.commit()
        return row.status


def _data(row):
    try:
        out = json.loads(row.data or "{}")
    except ValueError:
        return {}
    return out if isinstance(out, dict) else {}


def metric_json(row, comments=True):
    d = _data(row)
    out = dict(status=row.status, error=row.error, taken_at=promo.iso(row.taken_at), metrics=d.get("metrics") or {})
    if d.get("account"):
        out["account"] = d["account"]
    if comments and d.get("comments"):
        out["comments"] = d["comments"]
    return out


async def numbers(s, post_ids, comments=True):
    """{post id: {platform: {stage: metric_json}}}"""
    out = {}
    if not post_ids:
        return out
    for m in await s.scalars(select(PromoMetric).where(PromoMetric.post_id.in_(list(post_ids))).order_by(PromoMetric.taken_at)):
        out.setdefault(m.post_id, {}).setdefault(m.platform, {})[m.stage] = metric_json(m, comments)
    return out


def latest(per_platform):
    """{platform: the newest stage with numbers (else the newest at all), with its name}"""
    order = {name: i for i, (name, _) in enumerate(STAGES)}
    order["now"] = len(STAGES)
    out = {}
    for platform, stages in (per_platform or {}).items():
        ranked = sorted(stages.items(), key=lambda kv: order.get(kv[0], -1))
        ok = [kv for kv in ranked if kv[1]["status"] == "ok"]
        name, m = (ok or ranked)[-1]
        out[platform] = {**{k: v for k, v in m.items() if k != "comments"}, "stage": name}
    return out


# ---------------------------------------------------------------- the makers' knowledge (one SQLite file)

ABOUT = [
    ("posts", "", "every promo post: one per slot (one a day at 18:00 Berlin since 2026-12-26, 3 a day before), made by a maker, approved by the admin, published"),
    ("posts", "status", "making | review (waits for the admin) | approved | publishing | posted | manual | failed | skipped | deleted"),
    ("posts", "kind", "video | carousel | any (not made yet: the maker picks)"),
    ("posts", "slot_at / slot_berlin", "when it goes out (UTC / Berlin local time)"),
    ("posts", "revision", "number of the revision that is (or was) published; see revisions"),
    ("posts", "instagram_url / tiktok_url", "the post on the platform once posted"),
    ("posts", "winner", "1 = the admin starred it as a winner"),
    ("revisions", "", "every version of every post: what its maker made, what the admin asked for"),
    ("revisions", "feedback", "the admin's words that asked for this revision (empty = the first one)"),
    ("revisions", "notes", "the maker's own words: what it made / changed, its self-assessment"),
    ("revisions", "review", "JSON: the independent reviewers' last word {open, minor, rounds}"),
    ("revisions", "sound", "JSON: the Instagram library sound Instagram put on the Reel (null = our own music)"),
    ("revisions", "media", "JSON: its files [{kind, width, height, duration, plain, preview}] - `kb.py file <rev> <i>`"),
    ("revisions", "tokens", "what making it cost (all models, cache included)"),
    ("metrics", "", "a posted post's numbers on one platform at one stage: 1d / 3d / 7d after posting, now = asked by hand"),
    ("metrics", "status", "ok | private (only our account sees it: TikTok until its audit) | unavailable | error - only ok has numbers"),
    ("metrics", "reels_skip_rate", "% of plays that left within the first 3 s (Instagram Reels)"),
    ("metrics", "ig_reels_avg_watch_time", "average watch time per play, ms"),
    ("metrics", "followers", "our Instagram followers when the numbers were taken"),
    ("comments", "", "what people wrote under a posted post (newest stage)"),
    ("web_events", "", "the welcome page momentum.mal-zeta.de: every visit and every tap on its Google Play button. The bio "
                       "links lead there: instagram = /ig or Instagram's in-app browser, tiktok = /tt"),
    ("web_events", "visitor", "a daily hash: unique visitors per day, not traceable across days"),
    ("web_daily", "", "web_events per Berlin day and source: visits, unique visitors, Play taps"),
    ("signups_daily", "", "new Momentum accounts per Berlin day (many causes, not only our posts)"),
]


def _berlin(dt):
    return promo._local(dt).strftime("%Y-%m-%d %H:%M") if dt else None


async def kb_export(s):
    """The SQLite file a maker queries (bytes). Built fresh per request; only promo data, website counts and signups
    per day - no tokens, no config, no player."""
    posts = list(await s.scalars(select(PromoPost).order_by(PromoPost.slot_at)))
    revs = list(await s.scalars(select(PromoRevision).order_by(PromoRevision.id)))
    metrics = list(await s.scalars(select(PromoMetric).order_by(PromoMetric.taken_at)))
    web = (await s.execute(select(WebEvent.at, WebEvent.kind, WebEvent.source, WebEvent.ref_host, WebEvent.visitor)
                           .order_by(WebEvent.at))).all()
    joined = list(await s.scalars(select(User.created_at)))

    def build():
        con = sqlite3.connect(":memory:")
        con.execute("CREATE TABLE about (tbl TEXT, col TEXT, meaning TEXT)")
        con.executemany("INSERT INTO about VALUES (?, ?, ?)", ABOUT)
        con.execute("CREATE TABLE posts (id INTEGER PRIMARY KEY, kind TEXT, status TEXT, slot_at TEXT, slot_berlin TEXT, "
                    "posted_at TEXT, platforms TEXT, topic TEXT, hook TEXT, look TEXT, winner INTEGER, revision INTEGER, "
                    "instagram_url TEXT, tiktok_url TEXT, publish_error TEXT)")
        for p in posts:
            res = promo._result(p)
            url = lambda k: (res.get(k) or {}).get("url") if isinstance(res.get(k), dict) else None  # noqa: E731
            con.execute("INSERT INTO posts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (p.id, p.kind, p.status, promo.iso(p.slot_at), _berlin(p.slot_at), promo.iso(p.posted_at),
                         p.platforms, p.topic, p.hook, p.look, int(bool(p.winner)), p.revision, url("instagram"),
                         url("tiktok"), promo.publish_error(p)))
        con.execute("CREATE TABLE revisions (id INTEGER PRIMARY KEY, post_id INTEGER, number INTEGER, status TEXT, "
                    "feedback TEXT, caption TEXT, hashtags TEXT, topic TEXT, look TEXT, hook TEXT, notes TEXT, review TEXT, "
                    "sound TEXT, media TEXT, error TEXT, tokens INTEGER, created_at TEXT, finished_at TEXT)")
        for r in revs:
            media = [{k: m.get(k) for k in ("kind", "width", "height", "duration")}
                     | {"plain": bool(m.get("plain")), "preview": bool(m.get("preview"))} for m in json.loads(r.media or "[]")]
            con.execute("INSERT INTO revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (r.id, r.post_id, r.number, r.status, r.feedback, r.caption, r.hashtags, r.topic, r.look, r.hook,
                         r.notes, r.review, r.sound or None, json.dumps(media), r.error,
                         json.loads(r.usage or "{}").get("tokens"), promo.iso(r.created_at), promo.iso(r.finished_at)))
        keys = sorted({k for m in metrics for k in (_data(m).get("metrics") or {})} | set(METRICS))
        con.execute("CREATE TABLE metrics (post_id INTEGER, platform TEXT, stage TEXT, status TEXT, error TEXT, taken_at TEXT, "
                    "followers INTEGER, " + ", ".join(f'"{k}" REAL' for k in keys) + ")")
        con.execute("CREATE TABLE comments (post_id INTEGER, platform TEXT, text TEXT, likes INTEGER, at TEXT)")
        newest = {}
        for m in metrics:
            d = _data(m)
            vals = d.get("metrics") or {}
            con.execute(f"INSERT INTO metrics VALUES ({', '.join('?' * (7 + len(keys)))})",
                        (m.post_id, m.platform, m.stage, m.status, m.error, promo.iso(m.taken_at),
                         (d.get("account") or {}).get("followers_count"),
                         *[vals.get(k) if isinstance(vals.get(k), (int, float)) else None for k in keys]))
            if d.get("comments"):
                newest[(m.post_id, m.platform)] = d["comments"]
        for (post_id, platform), items in newest.items():
            con.executemany("INSERT INTO comments VALUES (?,?,?,?,?)",
                            [(post_id, platform, c.get("text"), c.get("likes"), c.get("at")) for c in items])
        con.execute("CREATE TABLE web_events (at TEXT, berlin_day TEXT, kind TEXT, source TEXT, ref_host TEXT, visitor TEXT)")
        con.executemany("INSERT INTO web_events VALUES (?,?,?,?,?,?)",
                        [(promo.iso(at), _berlin(at)[:10], kind, src, host, visitor) for at, kind, src, host, visitor in web])
        con.execute("CREATE VIEW web_daily AS SELECT berlin_day, source, SUM(kind = 'visit') AS visits, "
                    "COUNT(DISTINCT CASE WHEN kind = 'visit' THEN visitor END) AS unique_visitors, "
                    "SUM(kind = 'play') AS play_taps FROM web_events GROUP BY berlin_day, source")
        con.execute("CREATE TABLE signups_daily (berlin_day TEXT PRIMARY KEY, signups INTEGER)")
        days = {}
        for at in joined:
            if at is not None:
                day = _berlin(at)[:10]
                days[day] = days.get(day, 0) + 1
        con.executemany("INSERT INTO signups_daily VALUES (?, ?)", sorted(days.items()))
        con.commit()
        data = con.serialize()
        con.close()
        return data
    return await asyncio.to_thread(build)


# ---------------------------------------------------------------- routes

def register(app, db, job_only):
    app.promo_api_calls = {}

    @app.post("/api/promo-worker/revisions/<int:rev_id>/kb")
    @job_only
    async def maker_kb(rev_id):
        """Everything about our posts as one SQLite file (see kb_export)."""
        return Response(await kb_export(g.s), mimetype="application/vnd.sqlite3",
                        headers={"Content-Disposition": 'attachment; filename="kb.sqlite"'})

    @app.post("/api/promo-worker/revisions/<int:rev_id>/files/<int:other>/<int:index>")
    @job_only
    async def maker_file(rev_id, other, index):
        """A file of any revision (?v=plain | preview | thumb), as long as it's kept (promo.KEEP_DAYS)."""
        rev = await g.s.get(PromoRevision, other)
        media = json.loads(rev.media or "[]") if rev else []
        if not 0 <= index < len(media):
            return Response(status=404)
        m = media[index]
        key = m.get(request.args.get("v", "")) or m["key"]
        return await promo.serve(app.blobs, key)

    @app.post("/api/promo-worker/revisions/<int:rev_id>/api")
    @job_only
    async def maker_api(rev_id):
        """The maker's own questions to a platform, read only, with the server's token: {"platform", "method",
        "path", "params", "body"} -> {"data"} or {"error"}; MAX_API_CALLS per revision."""
        n = app.promo_api_calls.get(rev_id, 0)
        if n >= MAX_API_CALLS:
            return jsonify(error=f"at most {MAX_API_CALLS} requests per post")
        app.promo_api_calls[rev_id] = n + 1
        data = await request.get_json(force=True, silent=True) or {}
        ch = app.promo_channels.get(str(data.get("platform", "")))
        if ch is None or not ch.enabled:
            return jsonify(error=f"platform not connected; connected: {[k for k, c in app.promo_channels.items() if c.enabled]}")
        try:
            answer = await ch.read(promo.Context(g.s, app, PromoPost(result="{}"), ""), str(data.get("method", "GET")).upper(),
                                   data.get("path"), data.get("params"), data.get("body"))
        except ChannelError as e:
            return jsonify(error=str(e)[:2000])
        text = json.dumps(answer)
        return jsonify(data=answer) if len(text) <= 100_000 else jsonify(truncated=text[:100_000])

"""What our promo posts did on the platforms, and what the worker's analyst learns from it (owner's wish 2026-12-14).

- Numbers: `collect` (a task of its own, started by promo.run - never inside a request or the publishing round) asks
  every platform a posted post went to for its numbers `STAGES` after posting (channels' `insights`,
  promo_channels.py) -> PromoMetric. A platform that can't tell is stored as "private" (TikTok posts are SELF_ONLY
  until TikTok audits the app) or "unavailable" (no id, no video.list permission, channel off) and asked again at the
  next stage; one that didn't answer is tried again (RETRY_AFTER, MAX_TRIES). One platform failing never holds up the
  other. A stage missed by more than the gap to the next one is skipped (the next one covers it).
- Analysis: once the 3-day numbers are in (or ANALYZE_WAIT later with whatever came), the post gets a PromoAnalysis in
  the worker's queue (`/api/promo-worker/next` hands it out first, as `analysis`). The worker's analyst (Fable) gets
  every number we have - this post's stages, comments, followers, our earlier posts', signups per day - looks at the
  video / slides (`.../analyses/<id>/media/<i>`), researches on the web, may ask the platforms for more through the
  server (`.../analyses/<id>/api`: read only, the server's tokens, `api_token` valid while it runs) and answers with a
  report for the admin + proposals for the playbook. Every proposal needs evidence (our numbers with post ids) or
  sources (links) - owner's rule: no assumptions without research; others are dropped and named in the report.
- Playbook: the admin approves (text may be edited) / rejects proposals in the admin app; approved ones change
  PromoRule, and every following worker job gets the active rules (JOB.md "What our numbers showed"). Every change
  raises its version (Config `promo_playbook_version`); a revision keeps the version + rules its maker got
  (`PromoRevision.playbook`), so the analyst knows which playbook made a post (owner's wish 2026-12-15).
"""
import json
import logging
import re
import secrets
from datetime import timedelta

from quart import Response, g, jsonify, request
from sqlalchemy import func, select

from . import promo, webstats
from .db import PromoAnalysis, PromoMetric, PromoPost, PromoProposal, PromoRevision, PromoRule, User, utcnow
from .promo_channels import ChannelError, InsightsUnavailable

log = logging.getLogger(__name__)

STAGES = (("1d", timedelta(days=1)), ("3d", timedelta(days=3)), ("7d", timedelta(days=7)))
ANALYZE_STAGE = "3d"
ANALYZE_WAIT = timedelta(hours=12)      # after the 3-day stage: analyze with what came, even if a platform still fails
LOOK_BACK = timedelta(days=8)           # posts older than this get no more numbers
RETRY_AFTER = timedelta(hours=1)
MAX_TRIES = 6
PER_ROUND = 6                           # numbers asked for per collecting round
COLLECT_EVERY = 300                     # seconds between collecting rounds
HISTORY = 40                            # earlier posts the analyst compares with
MAX_PROPOSALS = 5
MAX_REPORT = 8000
MAX_API_CALLS = 80                      # the analyst's own platform requests per analysis
OPS = ("add", "change", "remove")
RULE_KINDS = ("rule", "experiment")
REPORT_LANG = "de"                      # the owner reads the reports
TEST_TOPIC = "TEST"                     # throwaway test posts ("TEST video") get no numbers and no analysis
PLAYBOOK_VERSION = "promo_playbook_version"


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


# ---------------------------------------------------------------- analyses

async def tick(s, now):
    """Part of promo.tick (database only): dead analyses fail, failed ones try again, due posts get one."""
    for a in await s.scalars(select(PromoAnalysis).where(
            PromoAnalysis.status == "making", PromoAnalysis.claimed_at < now - timedelta(hours=promo.STALE_HOURS))):
        a.status, a.error, a.finished_at, a.api_token = "failed", "the worker stopped (no answer for hours)", now, ""
    for a in await s.scalars(select(PromoAnalysis).where(
            PromoAnalysis.status == "failed", PromoAnalysis.tries < promo.AUTO_RETRIES,
            PromoAnalysis.finished_at <= now - promo.AUTO_RETRY_AFTER)):
        a.status, a.tries, a.progress, a.claimed_at = "queued", (a.tries or 0) + 1, "", None
    await queue_due(s, now)


async def queue_due(s, now):
    """Posts whose 3-day numbers are in (every platform answered or gave up), or ANALYZE_WAIT past that with at least
    one platform's numbers: an analysis each (once)."""
    done = set(await s.scalars(select(PromoAnalysis.post_id)))
    delay = dict(STAGES)[ANALYZE_STAGE]
    posts = [p for p in await s.scalars(select(PromoPost).where(
        PromoPost.status == "posted", PromoPost.posted_at.is_not(None), PromoPost.posted_at <= now - delay,
        PromoPost.posted_at > now - LOOK_BACK)) if p.id not in done and counts(p)]
    made = []
    for post in posts:
        rows = {m.platform: m for m in await s.scalars(select(PromoMetric).where(
            PromoMetric.post_id == post.id, PromoMetric.stage.in_([ANALYZE_STAGE, "7d"])))}
        platforms = [p for p in post.platforms.split(",") if p]
        settled = all(p in rows and (rows[p].status != "error" or rows[p].tries >= MAX_TRIES) for p in platforms)
        waited = now >= post.posted_at + delay + ANALYZE_WAIT
        if any(r.status == "ok" for r in rows.values()) and (settled or waited):
            s.add(PromoAnalysis(post_id=post.id))
            made.append(post.id)
    return made


async def signups(s, start, end):
    """New accounts per day (UTC) - what a post may have brought."""
    day = func.date(User.created_at)
    rows = await s.execute(select(day, func.count()).where(User.created_at >= start, User.created_at < end)
                           .group_by(day).order_by(day))
    return {str(d): n for d, n in rows.all()}


def _post_brief(post, rev):
    media = json.loads(rev.media) if rev is not None else []
    return dict(id=post.id, kind=post.kind, platforms=[p for p in post.platforms.split(",") if p],
                posted_at=promo.iso(post.posted_at), topic=post.topic, hook=post.hook, look=post.look,
                duration=next((m.get("duration") for m in media if m.get("kind") == "video"), None),
                caption=(rev.caption if rev else "")[:300], sound=_sound_brief(rev))


def _sound_brief(rev):
    """The Instagram sound the server attached (TikTok got our own music); None = our own music everywhere."""
    sound = promo.sound_of(rev)
    return {k: sound.get(k) for k in ("type", "title", "artist", "link", "why", "audio_volume", "video_volume")} \
        if sound else None


def _made_with_brief(rev):
    book = made_with(rev)
    return dict(version=book["version"], rule_ids=[r["id"] for r in book["rules"]]) if book else None


async def job_json(s, app, a, post):
    """Everything the analyst gets at once: the post (with the playbook it was made with), every number we have (its
    own + our earlier posts', each with its playbook version), the playbook now, open proposals, signups around the
    post."""
    rev = await promo.current_revision(s, post)
    feedback = [r.feedback[:300] for r in await s.scalars(select(PromoRevision).where(
        PromoRevision.post_id == post.id, PromoRevision.feedback != "").order_by(PromoRevision.number))][-5:]
    others = list(filter(counts, await s.scalars(select(PromoPost).where(
        PromoPost.status == "posted", PromoPost.id != post.id, PromoPost.posted_at.is_not(None))
        .order_by(PromoPost.posted_at.desc()).limit(HISTORY))))
    shown = {p.id: p.revision for p in others}
    revs = {r.post_id: r for r in await s.scalars(select(PromoRevision).where(
        PromoRevision.post_id.in_(list(shown)), PromoRevision.status == "ready")) if r.number == shown[r.post_id]}
    nums = await numbers(s, [post.id] + [p.id for p in others])
    rules = list(await s.scalars(select(PromoRule).where(PromoRule.active.is_(True)).order_by(PromoRule.id)))
    open_props = list(await s.scalars(select(PromoProposal).where(PromoProposal.status == "open").order_by(PromoProposal.id)))
    media = json.loads(rev.media) if rev is not None else []
    return dict(
        id=a.id, report_lang=REPORT_LANG,
        post={**_post_brief(post, rev), "hashtags": rev.hashtags if rev else "", "notes": (rev.notes if rev else "")[:2000],
              "admin_feedback": feedback, "links": {k: v.get("url") for k, v in promo._result(post).items()
                                                    if isinstance(v, dict) and v.get("url")},
              "media": [dict(index=i, kind=m.get("kind"), duration=m.get("duration"), width=m.get("width"),
                             height=m.get("height")) for i, m in enumerate(media)],
              "playbook": made_with(rev)},
        numbers=nums.get(post.id, {}),
        history=[{**_post_brief(p, revs.get(p.id)), "playbook": _made_with_brief(revs.get(p.id)),
                  "numbers": latest(nums.get(p.id))} for p in others],
        signups=await signups(s, post.posted_at - timedelta(days=7), post.posted_at + timedelta(days=8)),
        web=await webstats.summary(s, 14),
        playbook=dict(version=await playbook_version(s),
                      rules=[dict(id=r.id, kind=r.kind, text=r.text, why=r.why) for r in rules]),
        open_proposals=[dict(id=p.id, op=p.op, rule_id=p.rule_id, kind=p.kind, text=p.text) for p in open_props],
        api=dict(calls=MAX_API_CALLS, platforms=[k for k, ch in app.promo_channels.items() if ch.enabled]))


# ---------------------------------------------------------------- the playbook's versions

async def playbook_version(s):
    return int(await promo._config(s, PLAYBOOK_VERSION, "0") or 0)


async def playbook_changed(s):
    await promo._set_config(s, PLAYBOOK_VERSION, str(await playbook_version(s) + 1))


async def playbook_now(s):
    """The playbook a maker gets now: {"version", "rules": [{"id", "kind", "text"}]} (the active rules)."""
    rules = await s.scalars(select(PromoRule).where(PromoRule.active.is_(True)).order_by(PromoRule.id))
    return dict(version=await playbook_version(s), rules=[dict(id=r.id, kind=r.kind, text=r.text) for r in rules])


def made_with(rev):
    """The playbook a revision was made with ({"version", "rules"}), None = unknown (made before versions existed)."""
    return json.loads(rev.playbook) if rev is not None and rev.playbook else None


def clean_proposals(raw, rule_ids):
    """(valid proposals, why others were dropped). Valid = a known op / kind, text for add / change, an active rule
    for change / remove, and evidence (our numbers) or sources (http(s) links) - the owner's rule: never assume."""
    out, dropped = [], []
    for p in raw if isinstance(raw, list) else []:
        if not isinstance(p, dict):
            dropped.append("not an object")
            continue
        op, kind = p.get("op"), p.get("kind") or "rule"
        text = str(p.get("text") or "").strip()[:500]
        why = str(p.get("why") or "").strip()[:1200]
        evidence = [str(x).strip()[:300] for x in (p.get("evidence") or []) if str(x).strip()][:10] \
            if isinstance(p.get("evidence"), list) else []
        sources = [str(x).strip()[:500] for x in (p.get("sources") or []) if re.fullmatch(r"https?://\S+", str(x).strip())][:10] \
            if isinstance(p.get("sources"), list) else []
        try:
            rule_id = int(p["rule_id"]) if p.get("rule_id") is not None else None
        except (TypeError, ValueError):
            rule_id = None
        problem = ("unknown op" if op not in OPS else "unknown kind" if kind not in RULE_KINDS
                   else "no text" if op != "remove" and not text
                   else "no such rule" if op != "add" and rule_id not in rule_ids
                   else "no evidence and no sources" if not evidence and not sources else "")
        if problem:
            dropped.append(f"{(text or str(op))[:80]}: {problem}")
            continue
        out.append(dict(op=op, rule_id=rule_id if op != "add" else None, kind=kind, text=text, why=why,
                        evidence=evidence, sources=sources))
    return out[:MAX_PROPOSALS], dropped


async def apply_proposal(s, prop, who, text=None):
    """An approved proposal changes the playbook; one whose rule went away meanwhile is "stale"."""
    now = utcnow()
    text = (text or prop.text).strip()[:500]
    rule = await s.get(PromoRule, prop.rule_id) if prop.rule_id else None
    if prop.op != "add" and (rule is None or not rule.active):
        prop.status, prop.decided_at, prop.decided_by = "stale", now, who
        return None
    if prop.op == "add":
        rule = PromoRule(kind=prop.kind, text=text, why=prop.why, sources=prop.sources, proposal_id=prop.id)
        s.add(rule)
    elif prop.op == "change":
        rule.text, rule.why, rule.kind, rule.updated_at, rule.proposal_id = text, prop.why, prop.kind, now, prop.id
        rule.sources = prop.sources
    else:
        rule.active, rule.updated_at = False, now
    prop.text = text if prop.op != "remove" else prop.text
    prop.status, prop.decided_at, prop.decided_by = "approved", now, who
    await playbook_changed(s)
    return rule


def rule_json(r):
    return dict(id=r.id, kind=r.kind, text=r.text, why=r.why, sources=json.loads(r.sources or "[]"), active=r.active,
                created_at=promo.iso(r.created_at), updated_at=promo.iso(r.updated_at))


def proposal_json(p, rules=None):
    rule = (rules or {}).get(p.rule_id)
    return dict(id=p.id, analysis_id=p.analysis_id, op=p.op, rule_id=p.rule_id, rule_text=rule.text if rule else "",
                kind=p.kind, text=p.text, why=p.why, evidence=json.loads(p.evidence or "[]"),
                sources=json.loads(p.sources or "[]"), status=p.status, decided_at=promo.iso(p.decided_at),
                decided_by=p.decided_by, created_at=promo.iso(p.created_at))


async def analysis_json(s, a, post, props, rules, nums):
    return dict(id=a.id, status=a.status, progress=a.progress, report=a.report, error=a.error,
                created_at=promo.iso(a.created_at), finished_at=promo.iso(a.finished_at),
                usage=json.loads(a.usage or "{}"),
                post=dict(id=post.id, kind=post.kind, topic=post.topic, hook=post.hook, posted_at=promo.iso(post.posted_at)),
                numbers=latest(nums.get(post.id)), proposals=[proposal_json(p, rules) for p in props])


# ---------------------------------------------------------------- routes

def register(app, db, admin_only, api_error, worker_only, get_post):
    app.promo_api_calls = {}

    # ---- admin app

    @app.get("/api/admin/promo/learn")
    @admin_only
    async def admin_promo_learn():
        """The open proposals, the playbook (active rules) and the analyses, newest first (?before=<id> pages)."""
        s = g.s
        rules = {r.id: r for r in await s.scalars(select(PromoRule))}
        q = select(PromoAnalysis).order_by(PromoAnalysis.id.desc()).limit(20)
        if (before := request.args.get("before", type=int)):
            q = q.where(PromoAnalysis.id < before)
        analyses = list(await s.scalars(q))
        posts = {p.id: p for p in await s.scalars(select(PromoPost).where(
            PromoPost.id.in_({a.post_id for a in analyses})))} if analyses else {}
        props = list(await s.scalars(select(PromoProposal).where(
            PromoProposal.analysis_id.in_([a.id for a in analyses])).order_by(PromoProposal.id))) if analyses else []
        open_props = list(await s.scalars(select(PromoProposal).where(PromoProposal.status == "open")
                                          .order_by(PromoProposal.id.desc())))
        topics = {a.id: posts.get(a.post_id) for a in analyses}
        missing = {p.analysis_id for p in open_props} - set(topics)
        if missing:
            for a, post in (await s.execute(select(PromoAnalysis, PromoPost).join(
                    PromoPost, PromoPost.id == PromoAnalysis.post_id).where(PromoAnalysis.id.in_(missing)))).all():
                topics[a.id] = post
        nums = await numbers(s, list(posts), comments=False)
        return jsonify(
            proposals=[{**proposal_json(p, rules), "post": dict(id=topics[p.analysis_id].id, topic=topics[p.analysis_id].topic)
                        if topics.get(p.analysis_id) else None} for p in open_props],
            rules=[rule_json(r) for r in sorted(rules.values(), key=lambda r: r.id) if r.active],
            analyses=[await analysis_json(s, a, posts[a.post_id], [p for p in props if p.analysis_id == a.id], rules, nums)
                      for a in analyses if a.post_id in posts],
            open=len(open_props))

    @app.post("/api/admin/promo/proposals/<int:prop_id>")
    @admin_only
    async def admin_promo_proposal(prop_id):
        """{"decision": "approve" | "reject", "text"?: the rule as the admin wants it}"""
        prop = await g.s.get(PromoProposal, prop_id)
        if prop is None:
            raise api_error("Nicht gefunden", "Not found", 404)
        if prop.status != "open":
            raise api_error("Schon entschieden", "Already decided", 409)
        data = await request.get_json(force=True, silent=True) or {}
        who = g.user.username
        if data.get("decision") == "approve":
            text = str(data.get("text") or "").strip() or None
            await apply_proposal(g.s, prop, who, text)
        elif data.get("decision") == "reject":
            prop.status, prop.decided_at, prop.decided_by = "rejected", utcnow(), who
        else:
            raise api_error("approve oder reject", "approve or reject")
        await g.s.flush()
        rules = {r.id: r for r in await g.s.scalars(select(PromoRule))}
        return jsonify(proposal=proposal_json(prop, rules),
                       rules=[rule_json(r) for r in sorted(rules.values(), key=lambda r: r.id) if r.active])

    @app.delete("/api/admin/promo/rules/<int:rule_id>")
    @admin_only
    async def admin_promo_rule_delete(rule_id):
        rule = await g.s.get(PromoRule, rule_id)
        if rule is None:
            raise api_error("Nicht gefunden", "Not found", 404)
        if rule.active:
            rule.active, rule.updated_at = False, utcnow()
            await playbook_changed(g.s)
        return jsonify(ok=True)

    @app.post("/api/admin/promo/<int:post_id>/analyze")
    @admin_only
    async def admin_promo_analyze(post_id):
        """An analysis now (a posted post): fresh numbers first (stage "now"), then into the worker's queue."""
        post = await get_post(post_id)
        if post.status != "posted" or post.posted_at is None:
            raise api_error("Noch nicht gepostet", "Not posted yet", 409)
        if await g.s.scalar(select(func.count()).select_from(PromoAnalysis).where(
                PromoAnalysis.post_id == post.id, PromoAnalysis.status.in_(("queued", "making")))):
            raise api_error("Läuft schon", "Already running", 409)
        await g.s.commit()                                   # nothing held while the platforms answer
        for platform in [p for p in post.platforms.split(",") if p]:
            await snapshot(app, post.id, platform, "now")
        a = PromoAnalysis(post_id=post.id)
        g.s.add(a)
        await g.s.flush()
        app.promo_wake.set()
        return jsonify(analysis_id=a.id)

    # ---- the worker's analyst

    async def get_analysis(a_id):
        a = await g.s.get(PromoAnalysis, a_id)
        if a is None or a.status != "making":
            raise api_error("Keine laufende Analyse", "No running analysis", 409)
        return a

    @app.post("/api/promo-worker/analyses/<int:a_id>/media/<int:index>")
    @worker_only
    async def worker_analysis_media(a_id, index):
        """The posted revision's file `index` (the video / a slide) for the analyst to look at."""
        a = await get_analysis(a_id)
        post = await g.s.get(PromoPost, a.post_id)
        rev = await promo.current_revision(g.s, post)
        media = json.loads(rev.media) if rev is not None else []
        if not 0 <= index < len(media):
            raise api_error("Keine solche Datei", "No such file", 404)
        obj = await app.blobs.get(media[index]["key"])
        if not obj:
            raise api_error("Datei fehlt", "File missing", 404)
        return Response(obj[0], mimetype="video/mp4" if media[index].get("kind") == "video" else "image/png")

    @app.post("/api/promo-worker/analyses/<int:a_id>/progress")
    @worker_only
    async def worker_analysis_progress(a_id):
        a = await get_analysis(a_id)
        data = await request.get_json(force=True, silent=True) or {}
        a.progress = str(data.get("text", ""))[:200]
        a.claimed_at = utcnow()
        promo.apply_work_usage(a, data.get("usage"))
        app.promo_worker["seen"] = utcnow()
        return jsonify(ok=True)

    @app.post("/api/promo-worker/analyses/<int:a_id>/requeue")
    @worker_only
    async def worker_analysis_requeue(a_id):
        a = await get_analysis(a_id)
        data = await request.get_json(force=True, silent=True) or {}
        promo.apply_work_usage(a, data.get("usage"))
        a.status, a.claimed_at, a.progress, a.api_token = "queued", None, str(data.get("reason", ""))[:200], ""
        return jsonify(ok=True)

    @app.post("/api/promo-worker/analyses/<int:a_id>/fail")
    @worker_only
    async def worker_analysis_fail(a_id):
        a = await get_analysis(a_id)
        data = await request.get_json(force=True, silent=True) or {}
        promo.apply_work_usage(a, data.get("usage"))
        a.status, a.finished_at, a.api_token = "failed", utcnow(), ""
        a.error = str(data.get("error", "") or "failed")[:2000]
        return jsonify(ok=True)

    @app.post("/api/promo-worker/analyses/<int:a_id>/done")
    @worker_only
    async def worker_analysis_done(a_id):
        """{"report": markdown for the admin, "proposals": [{"op", "rule_id", "kind", "text", "why", "evidence": [..],
        "sources": [..]}], "usage"} - proposals without evidence / sources (or otherwise invalid) are dropped and named
        at the end of the report."""
        a = await get_analysis(a_id)
        data = await request.get_json(force=True, silent=True) or {}
        report = str(data.get("report") or "").strip()
        if not report:
            raise api_error("Bericht fehlt", "Report missing")
        rules = set(await g.s.scalars(select(PromoRule.id).where(PromoRule.active.is_(True))))
        props, dropped = clean_proposals(data.get("proposals"), rules)
        if dropped:
            report += ("\n\n_Verworfen (ohne Beleg oder ungültig): " if REPORT_LANG == "de"
                       else "\n\n_Dropped (no evidence or invalid): ") + "; ".join(dropped)[:800] + "_"
        a.report = report[:MAX_REPORT]
        for p in props:
            g.s.add(PromoProposal(analysis_id=a.id, op=p["op"], rule_id=p["rule_id"], kind=p["kind"], text=p["text"],
                                  why=p["why"], evidence=json.dumps(p["evidence"]), sources=json.dumps(p["sources"])))
        promo.apply_work_usage(a, data.get("usage"))
        a.status, a.finished_at, a.progress, a.api_token, a.error = "done", utcnow(), "", "", ""
        app.promo_api_calls.pop(a.id, None)
        return jsonify(ok=True, proposals=len(props), dropped=len(dropped))

    @app.post("/api/promo-worker/analyses/<int:a_id>/api")
    async def analysis_api(a_id):
        """The analyst's own questions to a platform, read only, with the server's token: {"platform", "method",
        "path", "params", "body"} -> {"data"} or {"error"}. Its key is the analysis' api_token (only while it runs,
        never through nginx), MAX_API_CALLS per analysis."""
        token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        if request.headers.get("X-Real-IP") or not token:
            return Response(status=404)
        async with db.session() as s:
            a = await s.get(PromoAnalysis, a_id)
            if a is None or a.status != "making" or not a.api_token or not secrets.compare_digest(token, a.api_token):
                return Response(status=404)
            n = app.promo_api_calls.get(a.id, 0)
            if n >= MAX_API_CALLS:
                return jsonify(error=f"at most {MAX_API_CALLS} requests per analysis")
            app.promo_api_calls[a.id] = n + 1
            data = await request.get_json(force=True, silent=True) or {}
            ch = app.promo_channels.get(str(data.get("platform", "")))
            if ch is None or not ch.enabled:
                return jsonify(error=f"platform not connected; connected: {[k for k, c in app.promo_channels.items() if c.enabled]}")
            post = await s.get(PromoPost, a.post_id)
            try:
                answer = await ch.read(promo.Context(s, app, post, ""), str(data.get("method", "GET")).upper(),
                                       data.get("path"), data.get("params"), data.get("body"))
            except ChannelError as e:
                return jsonify(error=str(e)[:2000])
            await s.commit()
            text = json.dumps(answer)
            return jsonify(data=answer) if len(text) <= 100_000 else jsonify(truncated=text[:100_000])

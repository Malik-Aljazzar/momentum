"""Promo posts (server/promo.py): the weekly batch, the worker's jobs, review in the admin app, publishing."""
import io
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs

from sqlalchemy import select
from werkzeug.datastructures import FileStorage

from .. import promo, promo_channels, promo_insights
from ..db import PromoPost, PromoRevision, utcnow
from ..limits import SERVER_TZ
from .test_admin import make_admin
from .test_social import png, run, user

TOKEN = "worker-secret"
WORKER = {"Authorization": f"Bearer {TOKEN}"}
FUTURE = datetime(2030, 1, 7, tzinfo=SERVER_TZ)          # a Monday


def fake_mp4():
    return b"\x00\x00\x00\x18ftypmp42" + bytes(4000)


async def admin(app, c):
    return await make_admin(app, c, await user(c, "boss"))


async def plan_week(app, monday=FUTURE):
    async with app.db.session() as s:
        made = await promo.make_week(s, monday, now=monday.replace(tzinfo=None) - timedelta(days=1))
        await s.commit()
        return [p.id for p in made]


async def next_job(c, claude=True, status=200):
    r = await c.post("/api/promo-worker/next", headers=WORKER, json={"claude": claude, "version": "t1"})
    assert r.status_code == status
    return (await r.get_json())["job"] if status == 200 else None


async def deliver(c, job, kind=None, files=None, meta=None, status=200):
    kind = kind or job["post"]["kind"]
    if files is None:
        files = ({"file0": FileStorage(io.BytesIO(fake_mp4()), "v.mp4", content_type="video/mp4"),
                  "thumb0": FileStorage(io.BytesIO(png(108, 192)), "t.png", content_type="image/png")}
                 if kind == "video" else
                 {f"file{i}": FileStorage(io.BytesIO(png(108, 135)), f"{i}.png", content_type="image/png") for i in range(2)})
    meta = meta or {"caption": "Phone down. Hit the gas.", "hashtags": ["habits", "#pixelart"],
                    "topic": f"topic of {job['revision_id']}", "look": "sunset banner",
                    "notes": "made it", "media": [{"width": 1080, "height": 1920, "duration": 24.5}]}
    r = await c.post(f"/api/promo-worker/revisions/{job['revision_id']}/done", headers=WORKER,
                     form={"meta": json.dumps(meta)}, files=files)
    assert r.status_code == status, await r.get_json()
    return await r.get_json()


async def tick(app, now):
    async with app.db.session() as s:
        await promo.tick(s, app, now=now)


def test_settings_and_the_weekly_batch(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)

    async def scenario(app, c):
        boss = await admin(app, c)
        cfg = (await boss.req("get", "/api/admin/promo/settings"))["settings"]
        assert cfg["on"] is False and cfg["lang"] == "en" and cfg["batch"] == {"day": 6, "time": "01:00"}
        assert [x["kind"] for x in cfg["slots"]].count("video") == 2 and len(cfg["slots"]) == 7
        await boss.req("put", "/api/admin/promo/settings", json={"lang": "fr"}, status=400)
        await boss.req("put", "/api/admin/promo/settings", json={"slots": [{"day": 7, "time": "18:00", "kind": "video"}]}, status=400)
        await boss.req("put", "/api/admin/promo/settings", json={"batch": {"day": 6, "time": "25:00"}}, status=400)

        # off: nothing happens at the batch time
        sunday_night = datetime(2030, 1, 6, 1, 30, tzinfo=SERVER_TZ)
        await tick(app, sunday_night.astimezone(timezone.utc).replace(tzinfo=None))
        assert (await boss.req("get", "/api/admin/promo?group=making"))["counts"]["making"] == 0

        cfg = (await boss.req("put", "/api/admin/promo/settings", json={"on": True, "lang": "de"}))["settings"]
        assert cfg["on"] is True and cfg["lang"] == "de"
        before = datetime(2030, 1, 6, 0, 30, tzinfo=SERVER_TZ)      # before Sunday 01:00
        await tick(app, before.astimezone(timezone.utc).replace(tzinfo=None))
        assert (await boss.req("get", "/api/admin/promo?group=making"))["counts"]["making"] == 0
        await tick(app, sunday_night.astimezone(timezone.utc).replace(tzinfo=None))
        res = await boss.req("get", "/api/admin/promo?group=making")
        assert res["counts"]["making"] == 7
        posts = res["posts"]
        assert [p["kind"] for p in posts].count("carousel") == 5
        assert {p["week"] for p in posts} == {"2030-W02"}
        assert posts[0]["slot_at"] == "2030-01-07T17:00:00Z"            # Monday 18:00 Berlin
        assert all(p["working"]["status"] == "queued" and p["current"] is None for p in posts)
        # once per week
        await tick(app, (sunday_night + timedelta(hours=3)).astimezone(timezone.utc).replace(tzinfo=None))
        assert (await boss.req("get", "/api/admin/promo?group=making"))["counts"]["making"] == 7
        # by hand: the slots of a week still ahead that don't exist yet
        assert (await boss.req("post", "/api/admin/promo/batch", json={"week": "next"}))["made"] in range(0, 8)
        assert (await boss.req("get", "/api/admin/promo?group=nope", status=400))
        assert (await c.get("/api/admin/promo")).status_code == 401

    run(tmp_path, scenario)


def test_the_worker_makes_posts_the_admin_reviews_and_approves(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)

    async def scenario(app, c):
        boss = await admin(app, c)
        ids = await plan_week(app)
        # only the worker, only from inside the server
        assert (await c.post("/api/promo-worker/next", json={"claude": True})).status_code == 404
        assert (await c.post("/api/promo-worker/next", headers={"Authorization": "Bearer nope"}, json={})).status_code == 404
        assert (await c.post("/api/promo-worker/next", headers={**WORKER, "X-Real-IP": "1.2.3.4"}, json={})).status_code == 404
        assert await next_job(c, claude=False) is None                  # no Claude login: nothing to do
        st = (await boss.req("get", "/api/admin/promo/settings"))["worker"]
        assert st["online"] is True and st["claude"] is False

        job = await next_job(c)
        assert job["post"]["id"] == ids[0] and job["post"]["kind"] == "carousel" and job["post"]["slides"] == 2
        assert job["number"] == 1 and job["feedback"] == "" and job["previous"] is None and job["lang"] == "en"
        assert await next_job(c) is None                                # one job at a time
        assert (await boss.req("get", "/api/admin/promo/settings"))["worker"]["busy"] == job["revision_id"]
        r = await c.post(f"/api/promo-worker/revisions/{job['revision_id']}/progress", headers=WORKER, json={"text": "rendering 1/2"})
        assert r.status_code == 200
        res = await boss.req("get", "/api/admin/promo?group=making")
        assert res["posts"][0]["working"]["progress"] == "rendering 1/2"

        # checked: the files a carousel needs, the caption, at most 5 hashtags
        await deliver(c, job, files={"file0": FileStorage(io.BytesIO(png()), "0.png", content_type="image/png")}, status=400)
        await deliver(c, job, meta={"caption": "x", "hashtags": ["a", "b", "c", "d", "e", "f"]}, status=400)
        await deliver(c, job, meta={"caption": "", "hashtags": []}, status=400)
        await deliver(c, job)
        res = await boss.req("get", "/api/admin/promo?group=review")
        assert res["counts"]["review"] == 1 and res["counts"]["making"] == 6
        post = res["posts"][0]
        cur = post["current"]
        assert post["status"] == "review" and post["topic"] == f"topic of {job['revision_id']}"
        assert cur["caption"] == "Phone down. Hit the gas." and cur["hashtags"] == "#habits #pixelart"
        assert [m["kind"] for m in cur["media"]] == ["image", "image"]
        slide = await boss.req("get", cur["media"][1]["url"])
        assert slide[:4] == b"\x89PNG"
        assert (await c.get(cur["media"][1]["url"])).status_code == 401     # admin only

        # the next job sees what was made (to make something different)
        job2 = await next_job(c)
        assert job2["post"]["id"] == ids[1] and job2["post"]["kind"] == "video"
        assert [h["topic"] for h in job2["history"]] == [f"topic of {job['revision_id']}"]
        await deliver(c, job2)
        video = (await boss.req("get", f"/api/admin/promo/{ids[1]}"))["post"]
        m = video["current"]["media"][0]
        assert m["kind"] == "video" and m["duration"] == 24.5 and m["thumb"].endswith("?thumb=1")
        # the video player reads ranges
        r = await c.get(m["url"], headers={**boss.h, "Range": "bytes=0-11"})
        assert r.status_code == 206 and (await r.get_data())[4:8] == b"ftyp"
        assert r.headers["Content-Range"] == f"bytes 0-11/{len(fake_mp4())}"

        # approved: goes out at its slot; no channel connected = post it by hand
        p = (await boss.req("post", f"/api/admin/promo/{ids[0]}/approve", json={}))["post"]
        assert p["status"] == "approved" and p["approved_by"] == "boss"
        res = await boss.req("get", "/api/admin/promo?group=planned")
        assert [x["id"] for x in res["posts"]] == [ids[0]]
        await tick(app, datetime(2030, 1, 7, 12, 0))                    # before the slot
        assert (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]["status"] == "approved"
        await tick(app, datetime(2030, 1, 7, 17, 1))
        p = (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]
        assert p["status"] == "manual"
        p = (await boss.req("post", f"/api/admin/promo/{ids[0]}/posted"))["post"]
        assert p["status"] == "posted" and p["posted_at"]
        assert [x["id"] for x in (await boss.req("get", "/api/admin/promo?group=posted"))["posts"]] == [ids[0]]
        await boss.req("post", f"/api/admin/promo/{ids[0]}/revise", json={"feedback": "x"}, status=409)

        # caption / hashtags / slot / platforms by hand
        p = (await boss.req("put", f"/api/admin/promo/{ids[1]}", json={
            "caption": "Free. No ads.", "hashtags": "#momentum #habittracker", "platforms": ["instagram"],
            "slot_at": "2030-01-08T19:30:00Z"}))["post"]
        assert p["current"]["caption"] == "Free. No ads." and p["platforms"] == ["instagram"]
        assert p["slot_at"] == "2030-01-08T19:30:00Z"
        await boss.req("put", f"/api/admin/promo/{ids[1]}", json={"platforms": ["myspace"]}, status=400)

    run(tmp_path, scenario)


def test_revisions_keep_the_old_ones_and_approve_now_publishes(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)

    class Fake(promo.Channel):
        def __init__(self, name, fail=False):
            self.name, self.enabled, self.fail, self.sent = name, True, fail, []

        async def publish(self, ctx, post, revision, files):
            if self.fail:
                raise RuntimeError("token expired")
            self.sent.append((post.id, revision.number, len(files)))
            return {"id": f"{self.name}-{post.id}"}

    async def scenario(app, c):
        boss = await admin(app, c)
        ids = await plan_week(app)
        await deliver(c, await next_job(c))
        # a revision: the old one stays the current one until the new one is ready
        await boss.req("post", f"/api/admin/promo/{ids[0]}/revise", json={"feedback": ""}, status=400)
        p = (await boss.req("post", f"/api/admin/promo/{ids[0]}/revise", json={"feedback": "Bigger text on slide 1"}))["post"]
        assert p["status"] == "making" and p["current"]["number"] == 1 and p["working"]["feedback"] == "Bigger text on slide 1"
        await boss.req("post", f"/api/admin/promo/{ids[0]}/revise", json={"feedback": "again"}, status=409)
        job = await next_job(c)                                         # the admin's feedback comes first
        assert job["post"]["id"] == ids[0] and job["number"] == 2 and job["feedback"] == "Bigger text on slide 1"
        assert job["previous"]["number"] == 1 and job["previous"]["caption"] == "Phone down. Hit the gas."
        await deliver(c, job, meta={"caption": "Bigger now", "hashtags": [], "topic": "t2", "look": "l2",
                                    "media": []})
        p = (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]
        assert p["status"] == "review" and p["current"]["number"] == 2 and p["current"]["caption"] == "Bigger now"
        assert [r["number"] for r in p["revisions"]] == [2, 1] and p["revisions"][1]["media"]   # still viewable

        # "fresh": something entirely different
        p = (await boss.req("post", f"/api/admin/promo/{ids[0]}/revise", json={"fresh": True}))["post"]
        assert p["working"]["feedback"].startswith("Make something entirely new")
        job = await next_job(c)
        r = await c.post(f"/api/promo-worker/revisions/{job['revision_id']}/fail", headers=WORKER, json={"error": "render crashed"})
        assert r.status_code == 200
        p = (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]
        assert p["status"] == "review" and p["current"]["number"] == 2      # the ready one stays
        assert p["revisions"][0]["status"] == "failed" and p["revisions"][0]["error"] == "render crashed"

        # approve now with connected channels: out at once
        ig, tt = Fake("instagram"), Fake("tiktok")
        app.promo_channels = {"instagram": ig, "tiktok": tt}
        p = (await boss.req("post", f"/api/admin/promo/{ids[0]}/approve", json={"now": True}))["post"]
        assert p["status"] == "publishing"                              # sent by a task of its own
        await promo.settle(app)
        p = (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]
        assert p["status"] == "posted" and p["result"] == {"instagram": {"id": f"instagram-{ids[0]}"},
                                                           "tiktok": {"id": f"tiktok-{ids[0]}"}}
        assert ig.sent == [(ids[0], 2, 2)]

        # one platform failing: failed, approving again tries again
        await deliver(c, await next_job(c))
        app.promo_channels = {"instagram": Fake("instagram"), "tiktok": Fake("tiktok", fail=True)}
        await boss.req("post", f"/api/admin/promo/{ids[1]}/approve", json={"now": True})
        await promo.settle(app)
        p = (await boss.req("get", f"/api/admin/promo/{ids[1]}"))["post"]
        assert p["status"] == "failed" and "token expired" in p["result"]["tiktok"]["error"]
        assert "token expired" in p["publish_error"] and p["failed"] == ""
        # not a dead end: it shows in the plan (with its past slot), not in "making"; no automatic second try
        planned = await boss.req("get", "/api/admin/promo?group=planned")
        assert ids[1] in [x["id"] for x in planned["posts"]] and planned["counts"]["planned"] >= 1
        making = await boss.req("get", "/api/admin/promo?group=making")
        assert ids[1] not in [x["id"] for x in making["posts"]]
        app.promo_channels = {"instagram": Fake("instagram"), "tiktok": Fake("tiktok")}
        await boss.req("post", f"/api/admin/promo/{ids[1]}/approve", json={"now": True})
        await promo.settle(app)
        p = (await boss.req("get", f"/api/admin/promo/{ids[1]}"))["post"]
        assert p["status"] == "posted"

        # skipped: its queue goes
        p = (await boss.req("post", f"/api/admin/promo/{ids[2]}/skip"))["post"]
        assert p["status"] == "skipped" and p["working"] is None
        await boss.req("post", f"/api/admin/promo/{ids[2]}/approve", json={}, status=409)

    run(tmp_path, scenario)


def test_failed_posts_get_one_more_try_dead_jobs_fail_old_files_go(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)
    monkeypatch.setattr(promo, "AUTO_RETRIES", 0)       # the automatic retries have their own test

    async def scenario(app, c):
        boss = await admin(app, c)
        ids = await plan_week(app)
        job = await next_job(c)
        await c.post(f"/api/promo-worker/revisions/{job['revision_id']}/fail", headers=WORKER, json={"error": "boom"})
        p = (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]
        assert p["status"] == "failed" and p["failed"] == "boom"
        slot = datetime(2030, 1, 7, 17, 0)
        await tick(app, slot - timedelta(hours=20))                     # too early for the second try
        assert (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]["status"] == "failed"
        await tick(app, slot - timedelta(hours=6))
        p = (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]
        assert p["status"] == "making" and p["working"]["number"] == 2
        job = await next_job(c)
        await c.post(f"/api/promo-worker/revisions/{job['revision_id']}/fail", headers=WORKER, json={"error": "boom"})
        await tick(app, slot - timedelta(hours=5))                      # only once
        assert (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]["status"] == "failed"

        # the server ran short of memory: the worker stops the job and puts it back - nothing failed
        job = await next_job(c)
        r = await c.post(f"/api/promo-worker/revisions/{job['revision_id']}/requeue", headers=WORKER,
                         json={"reason": "server busy"})
        assert r.status_code == 200
        p = (await boss.req("get", f"/api/admin/promo/{job['post']['id']}"))["post"]
        assert p["status"] == "making" and p["working"]["status"] == "queued" and p["working"]["progress"] == "server busy"
        again = await next_job(c)
        assert again["revision_id"] == job["revision_id"]
        # the worker restarted: what it had claimed goes back into the queue
        r = await c.post("/api/promo-worker/reset", headers=WORKER, json={})
        assert (await r.get_json())["requeued"] == 1
        assert (await next_job(c))["revision_id"] == job["revision_id"]
        assert (await c.post("/api/promo-worker/reset", json={})).status_code == 404

        # the worker died in the middle of a job
        r = await c.post("/api/promo-worker/reset", headers=WORKER, json={})
        job = await next_job(c)
        async with app.db.session() as s:
            rev = await s.get(PromoRevision, job["revision_id"])
            claimed = rev.claimed_at
        await tick(app, claimed + timedelta(hours=promo.STALE_HOURS, minutes=1))
        p = (await boss.req("get", f"/api/admin/promo/{job['post']['id']}"))["post"]
        assert p["revisions"][0]["status"] == "failed" and "worker stopped" in p["revisions"][0]["error"]

        # files of done posts go: other revisions after a week, the posted one after KEEP_DAYS
        job = await next_job(c)
        await deliver(c, job)
        pid = job["post"]["id"]
        await boss.req("post", f"/api/admin/promo/{pid}/revise", json={"feedback": "again"})
        await deliver(c, await next_job(c))
        await boss.req("post", f"/api/admin/promo/{pid}/posted")
        keys = []
        async with app.db.session() as s:
            post = await s.get(PromoPost, pid)
            for rev in await s.scalars(select(PromoRevision).where(PromoRevision.post_id == pid)):
                keys += [m["key"] for m in json.loads(rev.media)]
            posted = post.posted_at
        assert all([await app.blobs.stat(k) for k in keys])
        # storage lists them as their own category
        cats = {x["key"]: x for x in (await boss.req("get", "/api/admin/storage?refresh=1"))["categories"]}
        assert cats["promo"]["count"] == len(keys)
        await tick(app, posted + timedelta(days=promo.PURGE_DAYS + 1))
        p = (await boss.req("get", f"/api/admin/promo/{pid}"))["post"]
        assert p["revisions"][0]["media"] and not p["revisions"][1]["media"]
        await tick(app, posted + timedelta(days=promo.KEEP_DAYS + 1))
        p = (await boss.req("get", f"/api/admin/promo/{pid}"))["post"]
        assert not p["revisions"][0]["media"]
        assert not any([await app.blobs.stat(k) for k in keys])

        # the admin tries again by hand: the same job (its feedback); only while the latest one failed
        p = (await boss.req("post", f"/api/admin/promo/{ids[0]}/retry"))["post"]
        assert p["status"] == "making" and p["working"]["number"] == 3 and p["working"]["feedback"] == ""
        await boss.req("post", f"/api/admin/promo/{ids[0]}/retry", status=409)
        job = await next_job(c)
        assert job["revision_id"] == p["working"]["id"]
        await deliver(c, job)
        await boss.req("post", f"/api/admin/promo/{ids[0]}/revise", json={"feedback": "louder voice"})
        job = await next_job(c)
        await c.post(f"/api/promo-worker/revisions/{job['revision_id']}/fail", headers=WORKER, json={"error": "limit"})
        p = (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]
        assert p["status"] == "review" and p["failed"] == "limit"         # the ready one stays current
        p = (await boss.req("post", f"/api/admin/promo/{ids[0]}/retry"))["post"]
        assert p["working"]["feedback"] == "louder voice" and p["current"]["number"] == 3
        await boss.req("post", f"/api/admin/promo/{ids[0]}/skip")

    run(tmp_path, scenario)


def test_a_worker_makes_up_to_max_posts_at_once(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)

    async def scenario(app, c):
        boss = await admin(app, c)
        await plan_week(app)

        async def ask(**kw):
            r = await c.post("/api/promo-worker/next", headers=WORKER, json={"claude": True, "version": "2", **kw})
            return (await r.get_json())["job"]
        a = await ask(take=True, max=2)
        b = await ask(take=True, max=2, running=[a["revision_id"]])
        assert a and b and a["revision_id"] != b["revision_id"]
        assert await ask(take=True, max=2) is None                     # both places taken
        assert await ask() is None                                      # an old worker (max 1): no second job
        assert await ask(take=False, max=3) is None                     # a heartbeat never takes one
        w = (await boss.req("get", "/api/admin/promo"))["worker"]
        assert sorted(w["making"]) == sorted([a["revision_id"], b["revision_id"]]) and w["busy"] == min(w["making"])
        await deliver(c, a)
        assert (await ask(take=True, max=2))["revision_id"] not in (a["revision_id"], b["revision_id"])

    run(tmp_path, scenario)


def test_claudes_plan_limit_pauses_the_worker(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)

    async def usage_job(c, session, weekly, paused_until=None):
        r = await c.post("/api/promo-worker/next", headers=WORKER, json={
            "claude": True, "paused_until": paused_until,
            "usage": {"session": {"pct": session, "resets_at": "2030-01-01T10:00:00Z"},
                      "weekly": {"pct": weekly, "resets_at": "2030-01-05T05:00:00Z"}, "junk": 3}})
        return (await r.get_json())["job"]

    async def scenario(app, c):
        boss = await admin(app, c)
        await plan_week(app)
        cfg = (await boss.req("get", "/api/admin/promo/settings"))
        assert cfg["settings"]["limit"] == 80
        # at the limit (either window): alive, but no new job
        assert await usage_job(c, 89.2, 40) is None
        w = (await boss.req("get", "/api/admin/promo/settings"))["worker"]
        assert w["paused"] == "limit" and w["usage"] == {"session": {"pct": 89.2, "resets_at": "2030-01-01T10:00:00Z"},
                                                         "weekly": {"pct": 40.0, "resets_at": "2030-01-05T05:00:00Z"}}
        assert await usage_job(c, 20, 85) is None
        # the admin raises the limit: work goes on
        await boss.req("put", "/api/admin/promo/settings", json={"limit": 101}, status=400)
        assert (await boss.req("put", "/api/admin/promo/settings", json={"limit": 95}))["settings"]["limit"] == 95
        job = await usage_job(c, 89.2, 40)
        assert job is not None
        # the running job's heartbeat says when the limit is crossed: the worker stops it at its next step
        r = await c.post("/api/promo-worker/next", headers=WORKER, json={
            "claude": True, "take": False, "usage": {"session": {"pct": 96, "resets_at": ""}}})
        assert (await r.get_json()) == {"job": None, "paused": "limit"}
        # the admin's switch beats everything: nothing is handed out, a running job is told to wait
        assert (await boss.req("put", "/api/admin/promo/settings", json={"work": False}))["settings"]["work"] is False
        r = await c.post("/api/promo-worker/next", headers=WORKER, json={"claude": True, "take": True})
        assert (await r.get_json()) == {"job": None, "paused": "off"}
        assert (await boss.req("put", "/api/admin/promo/settings", json={"work": True}))["settings"]["work"] is True
        # Claude hit its limit in the middle: back into the queue, the worker waits for the reset
        r = await c.post(f"/api/promo-worker/revisions/{job['revision_id']}/requeue", headers=WORKER,
                         json={"reason": "paused: Claude's limit is reached, it goes on after the reset"})
        assert r.status_code == 200
        assert await usage_job(c, 100, 50, paused_until="2030-01-01T10:00:00Z") is None
        w = (await boss.req("get", "/api/admin/promo/settings"))["worker"]
        assert w["paused"] == "limit_hit" and w["paused_until"] == "2030-01-01T10:00:00Z"
        p = (await boss.req("get", f"/api/admin/promo/{job['post']['id']}"))["post"]
        assert p["status"] == "making" and p["working"]["status"] == "queued" and "limit" in p["working"]["progress"]
        # after the reset
        assert (await usage_job(c, 5, 50))["revision_id"] == job["revision_id"]
        assert (await boss.req("get", "/api/admin/promo/settings"))["worker"]["paused"] is None

    run(tmp_path, scenario)


def test_the_reviewers_open_points_reach_the_admin(tmp_path, monkeypatch):
    """Report #75: still not clean after the last fix round = delivered with the open points as a suggested revision."""
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)

    async def scenario(app, c):
        boss = await admin(app, c)
        ids = await plan_week(app)
        job = await next_job(c)
        await deliver(c, job, meta={
            "caption": "Free. No ads.", "hashtags": [], "topic": "GAME: boss fight", "notes": "",
            "review": {"open": ["00:00:13.6 layout: the phone is too small to read", "", 7, {"x": 1}],
                       "minor": ["x" * 2000] + [f"point {i}" for i in range(20)], "rounds": 3, "junk": True}})
        p = (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]
        review = p["current"]["review"]
        assert p["status"] == "review" and p["failed"] == ""
        assert review["open"] == ["00:00:13.6 layout: the phone is too small to read", "7"] and review["rounds"] == 3
        assert len(review["minor"]) == promo.MAX_REVIEW_ITEMS and len(review["minor"][0]) == promo.MAX_REVIEW_TEXT
        assert "junk" not in review
        # the suggestion becomes the next revision's feedback
        p = (await boss.req("post", f"/api/admin/promo/{ids[0]}/revise", json={"feedback": review["open"][0]}))["post"]
        assert p["working"]["feedback"] == review["open"][0]
        # a clean post has an empty review
        job2 = await next_job(c)
        await deliver(c, job2)
        assert (await boss.req("get", f"/api/admin/promo/{job2['post']['id']}"))["post"]["current"]["review"] == {}

    run(tmp_path, scenario)


def test_failed_revisions_try_again_by_themselves_and_alert_when_they_give_up(tmp_path, monkeypatch):
    """Owner's call 2026-12-08: a failure must never just sit there - two automatic retries (the worker hears the
    error), then the admin app's alerts say the post needs the admin."""
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)

    async def fail(c, job, error):
        r = await c.post(f"/api/promo-worker/revisions/{job['revision_id']}/fail", headers=WORKER, json={"error": error})
        assert r.status_code == 200

    async def scenario(app, c):
        boss = await admin(app, c)
        ids = await plan_week(app)
        since = (utcnow() - timedelta(seconds=5)).isoformat() + "Z"
        job = await next_job(c)
        assert job["last_error"] == ""
        await fail(c, job, "Claude crashed 3 times in a row.")
        assert (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]["status"] == "failed"
        await tick(app, utcnow() + timedelta(minutes=5))          # not yet
        assert (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]["working"] is None
        alerts = (await boss.req("get", f"/api/admin/alerts?since={since}"))["alerts"]
        assert not [a for a in alerts if a["kind"] == "promo"]               # a retry is still coming: no alarm
        for n in (1, 2):
            await tick(app, utcnow() + timedelta(minutes=21))
            p = (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]
            assert p["status"] == "making" and p["working"]["status"] == "queued", n
            job = await next_job(c)
            assert job["post"]["id"] == ids[0] and "crashed" in job["last_error"]
            await fail(c, job, f"Claude crashed again ({n}).")
        await tick(app, utcnow() + timedelta(minutes=21))          # two tries used up: it waits for the admin
        p = (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]
        assert p["status"] == "failed" and p["working"] is None and p["revisions_count"] == 3
        alerts = (await boss.req("get", f"/api/admin/alerts?since={since}"))["alerts"]
        promo_alerts = [a for a in alerts if a["kind"] == "promo"]
        assert [a["id"] for a in promo_alerts] == [f"promo-failed-{job['revision_id']}"]
        assert promo_alerts[0]["tab"] == "promo" and "again (2)" in promo_alerts[0]["text"]
        # the admin's retry starts the automatic tries over; a delivered post is "ready to review"
        await boss.req("post", f"/api/admin/promo/{ids[0]}/retry")
        job = await next_job(c)
        await deliver(c, job, meta={"caption": "Free. No ads.", "hashtags": [], "topic": "LIFE: snooze",
                                    "review": {"open": ["00:00:03 text: typo"]}})
        alerts = (await boss.req("get", f"/api/admin/alerts?since={since}"))["alerts"]
        ready = [a for a in alerts if a["id"] == f"promo-ready-{job['revision_id']}"][0]
        assert ready["text"] == "LIFE: snooze · 1 reviewer point(s) open"
        async with app.db.session() as s:
            assert (await s.get(PromoPost, ids[0])).auto_retries == 0

    run(tmp_path, scenario)


def test_admin_alerts_for_reports_content_and_a_silent_worker(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)

    async def scenario(app, c):
        boss = await admin(app, c)
        ann, ben = await user(c, "ann"), await user(c, "ben")
        await ann.req("get", "/api/admin/alerts", status=401)              # a game session
        await boss.req("get", "/api/admin/alerts?since=yesterday", status=400)
        first = await boss.req("get", "/api/admin/alerts")
        await ann.req("post", "/api/reports", json={"kind": "bug", "text": "Chat crashes"})
        await ann.req("post", "/api/reports", json={"kind": "feature", "text": "Dark mode"})
        ben_id = (await ben.req("get", "/api/state"))["state"]["user"]["id"]
        await ann.req("post", "/api/content-reports", json={"kind": "user", "id": ben_id, "reason": "spam"})
        res = await boss.req("get", f"/api/admin/alerts?since={first['now']}")
        alerts = {a["id"]: a for a in res["alerts"] if a["kind"] in ("reports", "content")}
        bug = next(a for a in alerts.values() if a["title"].startswith("New bug report"))
        assert bug["tab"] == "reports" and bug["text"] == "ann: Chat crashes"
        assert any(a["title"].startswith("New feature request") for a in alerts.values())
        content = next(a for a in alerts.values() if a["kind"] == "content")
        assert content["tab"] == "content" and "spam" in content["text"] and "ben" in content["text"]
        # nothing new since the last poll
        again = await boss.req("get", f"/api/admin/alerts?since={res['now']}")
        assert not [a for a in again["alerts"] if a["kind"] in ("reports", "content")]
        # German for a German phone
        r = await c.get(f"/api/admin/alerts?since={first['now']}", headers={**boss.h, "Accept-Language": "de"})
        assert any(a["title"].startswith("Neuer Bug-Report") for a in (await r.get_json())["alerts"])
        # posts wait and the worker hasn't been heard for a while
        await plan_week(app)
        app.promo_worker["seen"] = utcnow() - timedelta(minutes=20)
        silent = [a for a in (await boss.req("get", f"/api/admin/alerts?since={res['now']}"))["alerts"]
                  if a["id"].startswith("promo-silent-")]
        assert len(silent) == 1 and silent[0]["text"].startswith("7 post(s) waiting")
        app.promo_worker["seen"] = utcnow()
        assert not [a for a in (await boss.req("get", f"/api/admin/alerts?since={res['now']}"))["alerts"]
                    if a["id"].startswith("promo-silent-")]

    run(tmp_path, scenario)


def test_ideas_are_used_once_and_winners_show_their_hook(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)

    async def scenario(app, c):
        boss = await admin(app, c)
        ids = await plan_week(app)
        await boss.req("post", "/api/admin/promo/ideas", json={"text": "  \n "}, status=400)
        ideas = (await boss.req("post", "/api/admin/promo/ideas",
                                json={"text": "LIFE: snooze three times\n\nCRAFT: vehicle 4/13 reveal\nGAME: boss fight"}))["ideas"]
        assert [i["text"] for i in ideas] == ["LIFE: snooze three times", "CRAFT: vehicle 4/13 reveal", "GAME: boss fight"]
        ideas = (await boss.req("delete", f"/api/admin/promo/ideas/{ideas[2]['id']}"))["ideas"]
        assert len(ideas) == 2

        # the worker gets the open ideas, says which one it used, and its hook
        job = await next_job(c)
        assert [i["text"] for i in job["ideas"]] == ["LIFE: snooze three times", "CRAFT: vehicle 4/13 reveal"]
        await deliver(c, job, meta={"caption": "Snooze. Snooze. Snooze.", "hashtags": [], "topic": "LIFE: snooze button",
                                    "look": "night banner", "hook": "POV: your alarm, third time", "idea": ideas[0]["id"],
                                    "media": []})
        ideas = (await boss.req("get", "/api/admin/promo/ideas"))["ideas"]
        assert [(i["text"], i["used_post_id"]) for i in ideas] == [("CRAFT: vehicle 4/13 reveal", None),
                                                                   ("LIFE: snooze three times", ids[0])]
        p = (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]
        assert p["hook"] == "POV: your alarm, third time" and p["current"]["hook"] == p["hook"] and p["winner"] is False

        # a star only for posted posts; the next jobs see it with the hook
        await boss.req("post", f"/api/admin/promo/{ids[0]}/winner", json={"winner": True}, status=409)
        await boss.req("post", f"/api/admin/promo/{ids[0]}/posted")
        assert (await boss.req("post", f"/api/admin/promo/{ids[0]}/winner", json={"winner": True}))["post"]["winner"] is True
        job = await next_job(c)
        assert [i["text"] for i in job["ideas"]] == ["CRAFT: vehicle 4/13 reveal"]
        assert job["history"] == [{"kind": "carousel", "slot_at": "2030-01-07T17:00:00Z", "status": "posted",
                                   "topic": "LIFE: snooze button", "look": "night banner",
                                   "hook": "POV: your alarm, third time", "winner": True}]
        assert (await boss.req("post", f"/api/admin/promo/{ids[0]}/winner", json={"winner": False}))["post"]["winner"] is False

    run(tmp_path, scenario)


def test_the_worker_reports_what_a_revision_cost(tmp_path, monkeypatch):
    """Tokens are the worker's cumulative count (it survives requeues / the 5-hour limit); the server keeps the newest
    one, never a smaller one, and the post page adds its revisions up."""
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)

    def usage(tokens, **extra):
        return {"tokens": tokens, "models": {"claude-sonnet-5-5": {"input": 10, "output": 200, "cache_read": tokens - 500,
                                                                     "cache_write": 290}},
                "steps": {"claude": tokens}, **extra}

    async def scenario(app, c):
        boss = await admin(app, c)
        ids = await plan_week(app)
        job = await next_job(c)
        rev = job["revision_id"]

        async def post(path, body):
            r = await c.post(f"/api/promo-worker/revisions/{rev}/{path}", headers=WORKER, json=body)
            assert r.status_code == 200
            return (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]

        assert (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]["usage"] is None
        p = await post("progress", {"text": "x", "usage": usage(1000, week_start_pct=40.0, week_pct=40.5)})
        assert p["working"]["usage"]["tokens"] == 1000 and p["working"]["usage"]["week_start_pct"] == 40.0
        # the 5-hour limit hit: requeued with what was counted, then resumed - the count only grows
        p = await post("requeue", {"reason": "paused", "usage": usage(5000, week_start_pct=40.0, week_pct=41.0)})
        assert p["working"]["usage"]["tokens"] == 5000 and p["usage"] == {"tokens": 5000, "week_pct": 1.0}
        assert (await next_job(c))["revision_id"] == rev
        p = await post("progress", {"text": "late", "usage": usage(2000)})          # a stale report arriving late
        assert p["working"]["usage"]["tokens"] == 5000
        p = await post("progress", {"text": "y", "usage": {"tokens": 7000, "week_pct": 42.0, "junk": 1,
                                                           "models": {"m": {"output": "x", "input": -3}}}})
        u = p["working"]["usage"]
        assert u["tokens"] == 7000 and u["week_start_pct"] == 40.0 and u["week_pct"] == 42.0   # the start stays
        assert u["models"] == {"m": {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}} and "junk" not in u
        await deliver(c, job, meta={"caption": "Free.", "hashtags": [], "topic": "t", "usage": usage(9000, week_pct=43.0)})
        p = (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]
        assert p["usage"] == {"tokens": 9000, "week_pct": 3.0} and p["revisions"][0]["usage"]["steps"] == {"claude": 9000}

        # a second revision: the post's total adds up; a week reset in between (end < start) = share unknown for it
        await boss.req("post", f"/api/admin/promo/{ids[0]}/revise", json={"feedback": "again"})
        job2 = await next_job(c)
        r = await c.post(f"/api/promo-worker/revisions/{job2['revision_id']}/fail", headers=WORKER,
                         json={"error": "boom", "usage": usage(1000, week_start_pct=99.0, week_pct=2.0)})
        assert r.status_code == 200
        p = (await boss.req("get", f"/api/admin/promo/{ids[0]}"))["post"]
        assert p["usage"] == {"tokens": 10000, "week_pct": 3.0}

    run(tmp_path, scenario)


# ---------------------------------------------------------------- the real channels (promo_channels.py), HTTP scripted

class Http:
    """Stands in for promo_channels._http: rules (method, url part, [answers]) in order; the last answer repeats."""

    def __init__(self, *rules):
        self.rules = [(m, part, list(answers)) for m, part, answers in rules]
        self.calls = []

    async def __call__(self, method, url, data=None, headers=None, timeout=30):
        self.calls.append((method, url, data, headers))
        for m, part, answers in self.rules:
            if m == method and part in url:
                answer = answers.pop(0) if len(answers) > 1 else answers[0]
                if isinstance(answer, Exception):
                    raise answer
                return 200, answer
        raise AssertionError(f"unscripted {method} {url}")

    def form(self, part):
        return [parse_qs(c[2].decode()) for c in self.calls if c[0] == "POST" and part in c[1] and isinstance(c[2], bytes)]


async def ready_posts(app, c):
    """ids[0] = carousel, ids[1] = video, both with a ready revision."""
    ids = await plan_week(app)
    await deliver(c, await next_job(c))
    await deliver(c, await next_job(c))
    return ids


async def set_platforms(boss, post_id, platforms):
    await boss.req("put", f"/api/admin/promo/{post_id}", json={"platforms": platforms})


async def post_state(boss, post_id):
    return (await boss.req("get", f"/api/admin/promo/{post_id}"))["post"]


def test_instagram_carousel_waits_for_finished_and_publishes(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)
    monkeypatch.setattr(promo_channels, "POLL_SECONDS", 0)
    http = Http(("GET", "refresh_access_token", [{"access_token": "rotated"}]),
                ("GET", "permalink", [{"permalink": "https://www.instagram.com/p/abc/"}]),
                ("GET", "status_code", [{"status_code": "IN_PROGRESS"}, {"status_code": "FINISHED"}]),
                ("POST", "media_publish", [{"id": "m1"}]),
                ("POST", "/media", [{"id": "c1"}, {"id": "c2"}, {"id": "parent"}]))
    monkeypatch.setattr(promo_channels, "_http", http)

    async def scenario(app, c):
        boss = await admin(app, c)
        ids = await ready_posts(app, c)
        await set_platforms(boss, ids[0], ["instagram"])
        app.promo_channels = {"instagram": promo_channels.Instagram("17841", "seed-token")}
        p = (await boss.req("post", f"/api/admin/promo/{ids[0]}/approve", json={"now": True}))["post"]
        assert p["status"] == "publishing"
        await promo.settle(app)
        p = await post_state(boss, ids[0])
        assert p["status"] == "posted" and p["result"]["instagram"] == {"id": "m1", "url": "https://www.instagram.com/p/abc/"}
        kids = http.form("/media")
        assert [k.get("is_carousel_item") for k in kids[:2]] == [["true"], ["true"]] and all("caption" not in k for k in kids[:2])
        assert kids[0]["image_url"][0].startswith("https://") and kids[0]["image_url"][0].endswith(".jpg")
        assert kids[2]["media_type"] == ["CAROUSEL"] and kids[2]["children"] == ["c1,c2"] and "Phone down" in kids[2]["caption"][0]
        assert len([x for x in http.calls if "status_code" in x[1]]) >= 4        # c1 IN_PROGRESS -> FINISHED, c2, parent
        assert http.form("media_publish")[0]["creation_id"] == ["parent"]
        async with app.db.session() as s:                                         # the refreshed token is the one now
            assert await promo._config(s, "promo_ig_token") == "rotated"

    run(tmp_path, scenario)


def test_a_reel_gets_an_instagram_sound_over_its_version_without_music(tmp_path, monkeypatch):
    """Owner's wish 2026-12-15: the makers may pick a trending Instagram sound (licensed, attached by Instagram when we
    publish) - the Reel is then the video without our music + that sound; other platforms get our own music."""
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)
    monkeypatch.setattr(promo_channels, "POLL_SECONDS", 0)
    http = Http(("GET", "refresh_access_token", [{"access_token": "rotated"}]),
                ("GET", "ig_audio", [{"audio": [{"audio_id": "1372666635060078", "title": "Breathtaker",
                                                 "display_artist": "Giulio Cercato", "duration_in_ms": 60035,
                                                 "audio_type": "music", "download_url": "https://cdn.example/a.m4a"},
                                                {"audio_id": "x1", "title": "broken"}]}]),
                ("GET", "permalink", [{"permalink": "https://www.instagram.com/reel/abc/"}]),
                ("GET", "status_code", [{"status_code": "FINISHED"}]),
                ("POST", "media_publish", [{"id": "m1"}]),
                ("POST", "/media", [{"id": "r1"}]))
    monkeypatch.setattr(promo_channels, "_http", http)

    async def scenario(app, c):
        boss = await admin(app, c)
        ids = await plan_week(app)
        carousel = await next_job(c)
        rid = carousel["revision_id"]
        key = {"Authorization": f"Bearer {promo.sound_key(TOKEN, rid)}"}
        search = f"/api/promo-worker/revisions/{rid}/sounds"
        r = await c.post(search, headers=key, json={"type": "music"})
        assert (await r.get_json()) == {"error": "instagram is not connected"}
        app.promo_channels = {"instagram": promo_channels.Instagram("17841", "seed-token")}
        r = await c.post(search, headers=key, json={"type": "music"})
        assert (await r.get_json())["sounds"] == [{
            "audio_id": "1372666635060078", "type": "music", "title": "Breathtaker", "artist": "Giulio Cercato",
            "duration": 60.0, "link": "https://www.instagram.com/reels/audio/1372666635060078/",
            "preview": "https://cdn.example/a.m4a"}]
        asked = [x[1] for x in http.calls if "ig_audio" in x[1]][-1]
        assert "audio_type=music" in asked and "user_id=17841" in asked and "search_query" not in asked
        await c.post(search, headers=key, json={"type": "original", "q": "8 bit"})
        asked = [x[1] for x in http.calls if "ig_audio" in x[1]][-1]
        assert "audio_type=original_sound" in asked and "search_query=8+bit" in asked
        r = await c.post(search, headers=key, json={"type": "hits"})
        assert r.status_code == 400
        for headers in ({**key, "X-Real-IP": "1.2.3.4"}, WORKER,                  # never through nginx, only its key
                        {"Authorization": f"Bearer {promo.sound_key(TOKEN, rid + 1)}"}):
            assert (await c.post(search, headers=headers, json={})).status_code == 404
        sound = {"audio_id": "1372666635060078", "type": "music", "title": "Breathtaker", "artist": "Giulio Cercato",
                 "why": "trending upbeat, fits the race", "sources": ["https://www.youtube.com/watch?v=x", "not a link"]}
        await deliver(c, carousel, meta={"caption": "c", "hashtags": [], "sound": sound}, status=400)   # videos only
        await deliver(c, carousel)
        assert (await c.post(search, headers=key, json={})).status_code == 404   # made: its key ended
        video = await next_job(c)

        def files(plain=True):
            out = {"file0": FileStorage(io.BytesIO(fake_mp4()), "v.mp4", content_type="video/mp4"),
                   "thumb0": FileStorage(io.BytesIO(png(108, 192)), "t.png", content_type="image/png")}
            if plain:
                out["plain0"] = FileStorage(io.BytesIO(b"no-music-mp4"), "plain.mp4", content_type="video/mp4")
            return out
        meta = {"caption": "Phone down.", "hashtags": [], "media": [{"width": 1080, "height": 1920, "duration": 20}]}
        res = await deliver(c, video, files=files(False), meta={**meta, "sound": sound}, status=400)
        assert "plain0" in res["error"]
        await deliver(c, video, files=files(), meta={**meta, "sound": {**sound, "audio_id": "abc"}}, status=400)
        await deliver(c, video, files=files(), meta={**meta, "sound": {**sound, "audio_volume": 500}})
        p = await post_state(boss, ids[1])
        assert p["current"]["sound"] == {
            "audio_id": "1372666635060078", "type": "music", "title": "Breathtaker", "artist": "Giulio Cercato",
            "link": "https://www.instagram.com/reels/audio/1372666635060078/", "why": "trending upbeat, fits the race",
            "sources": ["https://www.youtube.com/watch?v=x"], "audio_volume": 100, "video_volume": 100}
        await set_platforms(boss, ids[1], ["instagram"])
        await boss.req("post", f"/api/admin/promo/{ids[1]}/approve", json={"now": True})
        await promo.settle(app)
        p = await post_state(boss, ids[1])
        assert p["status"] == "posted" and p["result"]["instagram"]["id"] == "m1"
        reel = http.form("/media")[0]
        assert reel["media_type"] == ["REELS"] and reel["video_url"][0].endswith(".mp4?plain=1")
        assert json.loads(reel["audio_configuration"][0]) == {"audio_id": "1372666635060078", "audio_volume": 100,
                                                              "video_volume": 100}
        url = reel["video_url"][0]
        r = await c.get(url[url.index("/api/promo-public/"):])
        assert await r.get_data() == b"no-music-mp4"                       # Instagram fetches the version without music
        r = await c.get(url[url.index("/api/promo-public/"):url.index("?")])
        assert await r.get_data() == fake_mp4()
        async with app.db.session() as s:                                    # the file goes with the revision's others
            rev = await s.scalar(select(PromoRevision).where(PromoRevision.post_id == ids[1]))
            brief = promo_insights._post_brief(await s.get(PromoPost, ids[1]), rev)     # what the analyst reads
            assert brief["sound"]["title"] == "Breathtaker" and brief["sound"]["link"].endswith("/1372666635060078/")
            plain = json.loads(rev.media)[0]["plain"]
            await promo.delete_files(app.blobs, rev)
            assert await app.blobs.get(plain) is None

    run(tmp_path, scenario)


def test_a_published_container_is_taken_over_on_resume(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)
    http = Http(("GET", "refresh_access_token", [{"access_token": "t2"}]),
                ("GET", "status_code", [{"status_code": "PUBLISHED"}]))
    monkeypatch.setattr(promo_channels, "_http", http)

    async def scenario(app, c):
        boss = await admin(app, c)
        ids = await ready_posts(app, c)
        await set_platforms(boss, ids[0], ["instagram"])
        app.promo_channels = {"instagram": promo_channels.Instagram("17841", "seed-token")}
        async with app.db.session() as s:                      # the server stopped after Instagram took the post
            post = await s.get(PromoPost, ids[0])
            post.status, post.result = "publishing", json.dumps({"instagram": {"creation_id": "c9"}})
            await s.commit()
        await tick(app, utcnow())
        await promo.settle(app)
        p = await post_state(boss, ids[0])
        assert p["status"] == "posted" and p["result"]["instagram"]["id"] == "c9"
        assert not [x for x in http.calls if x[0] == "POST"]               # nothing was sent again

    run(tmp_path, scenario)


def test_tiktok_chunk_plan_never_declares_a_single_chunk_smaller_than_the_video():
    mb = 1024 * 1024
    assert promo_channels.tiktok_chunks(3 * mb) == (3 * mb, 1)
    assert promo_channels.tiktok_chunks(12 * mb) == (12 * mb, 1)       # was (10 MB, 1): TikTok said "chunk size is invalid"
    assert promo_channels.tiktok_chunks(25 * mb) == (10 * mb, 2)       # the last chunk takes the rest (15 MB)


def test_tiktok_refresh_rotates_and_persists_both_tokens(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)
    monkeypatch.setattr(promo_channels, "POLL_SECONDS", 0)
    http = Http(("POST", "oauth/token", [{"access_token": "A1", "expires_in": 86400, "refresh_token": "R2"}]),
                ("POST", "creator_info", [{"data": {"privacy_level_options": ["SELF_ONLY"]}, "error": {"code": "ok"}}]),
                ("POST", "video/init", [{"data": {"publish_id": "v1", "upload_url": "https://up.example/u"},
                                         "error": {"code": "ok"}}]),
                ("PUT", "up.example", [{}]),
                ("POST", "status/fetch", [{"data": {"status": "PROCESSING_UPLOAD"}, "error": {"code": "ok"}},
                                          {"data": {"status": "PUBLISH_COMPLETE", "publicaly_available_post_id": ["777"]},
                                           "error": {"code": "ok"}}]))
    monkeypatch.setattr(promo_channels, "_http", http)

    async def scenario(app, c):
        boss = await admin(app, c)
        ids = await ready_posts(app, c)
        await set_platforms(boss, ids[1], ["tiktok"])
        app.promo_channels = {"tiktok": promo_channels.TikTok("key", "secret", "seed-refresh")}
        await boss.req("post", f"/api/admin/promo/{ids[1]}/approve", json={"now": True})
        await promo.settle(app)
        p = await post_state(boss, ids[1])
        assert p["status"] == "posted" and p["result"]["tiktok"]["id"] == "777" and "SELF_ONLY" in p["result"]["tiktok"]["note"]
        refresh = [x for x in http.calls if "oauth/token" in x[1]][0]
        assert parse_qs(refresh[2].decode())["refresh_token"] == ["seed-refresh"]      # the .env value was only the seed
        async with app.db.session() as s:
            assert await promo._config(s, "promo_tt_access") == "A1"
            assert await promo._config(s, "promo_tt_refresh") == "R2"
        init = json.loads([x for x in http.calls if "video/init" in x[1]][0][2])
        assert init["post_info"]["privacy_level"] == "SELF_ONLY" and init["source_info"]["total_chunk_count"] == 1
        put = [x for x in http.calls if x[0] == "PUT"][0]
        size = init["source_info"]["video_size"]
        assert put[3]["Content-Range"] == f"bytes 0-{size - 1}/{size}" and len(put[2]) == size
        # a photo carousel isn't sent to TikTok: that platform stays for the owner's hands
        await set_platforms(boss, ids[0], ["tiktok"])
        p = (await boss.req("post", f"/api/admin/promo/{ids[0]}/approve", json={"now": True}))["post"]
        assert p["status"] == "manual"

    run(tmp_path, scenario)


def test_a_publishing_post_without_saved_ids_is_never_sent_again(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)

    class Fake(promo.Channel):
        name, enabled = "instagram", True

        def __init__(self):
            self.sent = []

        async def publish(self, ctx, post, revision, files):
            self.sent.append(post.id)
            return {"id": "x"}

    async def scenario(app, c):
        boss = await admin(app, c)
        ids = await ready_posts(app, c)
        await set_platforms(boss, ids[0], ["instagram"])
        fake = Fake()
        app.promo_channels = {"instagram": fake}
        async with app.db.session() as s:
            (await s.get(PromoPost, ids[0])).status = "publishing"
            await s.commit()
        await tick(app, utcnow())
        await promo.settle(app)
        await tick(app, utcnow())
        await promo.settle(app)
        p = await post_state(boss, ids[0])
        assert p["status"] == "failed" and "check the account" in p["result"]["instagram"]["error"]
        assert fake.sent == []
        # approving it again is the owner's decision: that sends
        await boss.req("post", f"/api/admin/promo/{ids[0]}/approve", json={"now": True})
        await promo.settle(app)
        assert fake.sent == [ids[0]] and (await post_state(boss, ids[0]))["status"] == "posted"

    run(tmp_path, scenario)


def test_public_files_need_the_right_signature(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)

    async def scenario(app, c):
        await admin(app, c)
        ids = await ready_posts(app, c)
        async with app.db.session() as s:
            secret = await promo.public_secret(s)
            slide = await promo.current_revision(s, await s.get(PromoPost, ids[0]))
            video = await promo.current_revision(s, await s.get(PromoPost, ids[1]))
        sig = promo.sign(secret, slide.id, 0)
        assert (await c.get(f"/api/promo-public/{slide.id}/0/{'0' * 32}.jpg")).status_code == 404
        assert (await c.get(f"/api/promo-public/{slide.id}/1/{sig}.jpg")).status_code == 404       # signed for slide 0
        assert (await c.get(f"/api/promo-public/{slide.id}/0/{sig}.mp4")).status_code == 404       # a picture isn't a video
        r = await c.get(f"/api/promo-public/{slide.id}/0/{sig}.jpg")
        assert r.status_code == 200 and r.content_type == "image/jpeg" and (await r.get_data())[:2] == b"\xff\xd8"
        r = await c.get(f"/api/promo-public/{slide.id}/0/{sig}.jpg", headers={"Range": "bytes=0-9"})
        assert r.status_code == 206 and len(await r.get_data()) == 10
        r = await c.get(f"/api/promo-public/{video.id}/0/{promo.sign(secret, video.id, 0)}.mp4", headers={"Range": "bytes=0-3"})
        assert r.status_code == 206 and r.content_type == "video/mp4"

    run(tmp_path, scenario)


def test_slides_are_padded_into_instagrams_ratio():
    from PIL import Image
    for size, expect in (((1080, 1920), (1080, 1350)), ((2000, 500), (1080, 565)), ((1080, 1350), (1080, 1350))):
        buf = io.BytesIO()
        Image.new("RGB", size, (200, 30, 30)).save(buf, "PNG")
        out = Image.open(io.BytesIO(promo_channels.instagram_jpeg(buf.getvalue())))
        assert out.format == "JPEG"
        assert abs(out.width - expect[0]) <= 1 and abs(out.height - expect[1]) <= 1, (size, out.size)


def test_a_post_deleted_by_hand_leaves_every_list(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)

    async def scenario(app, c):
        boss = await admin(app, c)
        ids = await plan_week(app)
        await boss.req("post", f"/api/admin/promo/{ids[0]}/deleted", status=409)       # not posted yet
        async with app.db.session() as s:
            post = await s.get(PromoPost, ids[0])
            post.status, post.winner = "posted", True
            await s.commit()
        before = (await boss.req("get", "/api/admin/promo?group=posted"))["counts"]["posted"]
        p = (await boss.req("post", f"/api/admin/promo/{ids[0]}/deleted"))["post"]
        assert p["status"] == "deleted" and not p["winner"]
        counts = (await boss.req("get", "/api/admin/promo?group=posted"))["counts"]
        assert counts["posted"] == before - 1
        for group in promo.GROUPS:
            listed = (await boss.req("get", f"/api/admin/promo?group={group}"))["posts"]
            assert ids[0] not in [x["id"] for x in listed]

    run(tmp_path, scenario)

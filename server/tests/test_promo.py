"""Promo posts (server/promo.py): the weekly batch, the worker's jobs, review in the admin app, publishing."""
import io
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from werkzeug.datastructures import FileStorage

from .. import promo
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

        async def publish(self, post, revision, files):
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
        assert p["status"] == "posted" and p["result"] == {"instagram": {"id": f"instagram-{ids[0]}"},
                                                           "tiktok": {"id": f"tiktok-{ids[0]}"}}
        assert ig.sent == [(ids[0], 2, 2)]

        # one platform failing: failed, approving again tries again
        await deliver(c, await next_job(c))
        app.promo_channels = {"instagram": Fake("instagram"), "tiktok": Fake("tiktok", fail=True)}
        p = (await boss.req("post", f"/api/admin/promo/{ids[1]}/approve", json={"now": True}))["post"]
        assert p["status"] == "failed" and "token expired" in p["result"]["tiktok"]["error"]
        app.promo_channels = {"instagram": Fake("instagram"), "tiktok": Fake("tiktok")}
        p = (await boss.req("post", f"/api/admin/promo/{ids[1]}/approve", json={"now": True}))["post"]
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

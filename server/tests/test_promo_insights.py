"""The platforms' numbers of posted promo posts and the makers' knowledge (server/promo_insights.py)."""
import json
import sqlite3
from datetime import datetime, timedelta

from sqlalchemy import select

from .. import promo, promo_channels, promo_insights
from ..db import PromoMetric, PromoPost, User, WebEvent, utcnow
from ..promo_channels import ChannelError
from .test_promo import TOKEN, WORKER, Http, admin, deliver, fake_mp4, next_job, plan_week, ready_posts
from .test_social import run

NOW = datetime(2030, 2, 1, 12, 0)
REFUSED = ChannelError('HTTP 400: {"error":{"message":"(#100) The Media Insights API does not support the '
                       'reels_skip_rate metric for this media product type."}}')


def channels():
    return {"instagram": promo_channels.Instagram("17841", "EAA-system-token"),       # a system user token: no refresh
            "tiktok": promo_channels.TikTok("key", "secret", "seed")}


async def posted(app, post_id, result, posted_at, platforms=None):
    async with app.db.session() as s:
        post = await s.get(PromoPost, post_id)
        post.status, post.posted_at, post.result = "posted", posted_at, json.dumps(result)
        post.platforms = platforms or ",".join(result)
        await s.commit()


async def tiktok_login(app, scope=""):
    async with app.db.session() as s:
        await promo._set_config(s, "promo_tt_access", "A1")
        await promo._set_config(s, "promo_tt_expires", (utcnow() + timedelta(hours=20)).isoformat())
        await promo._set_config(s, "promo_tt_scope", scope)
        await s.commit()


async def metrics(app, post_id):
    async with app.db.session() as s:
        return {(m.platform, m.stage): m for m in await s.scalars(select(PromoMetric).where(PromoMetric.post_id == post_id))}


def test_the_stage_due_is_the_latest_whose_time_has_come():
    t0 = NOW
    assert promo_insights.stage_due(t0, t0 + timedelta(hours=23)) is None
    assert promo_insights.stage_due(t0, t0 + timedelta(days=1, hours=1)) == "1d"
    assert promo_insights.stage_due(t0, t0 + timedelta(days=4)) == "3d"          # 1d missed: 3d covers it
    assert promo_insights.stage_due(t0, t0 + timedelta(days=7, hours=2)) == "7d"


def test_instagram_numbers_drop_refused_metrics_and_keep_comments(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)
    http = Http(("GET", "/insights?", [REFUSED, {"data": [{"name": "views", "values": [{"value": 135}]},
                                                         {"name": "ig_reels_avg_watch_time", "values": [{"value": 5564}]}]}]),
                ("GET", "/comments?", [{"data": [{"text": "lol same", "like_count": 2, "timestamp": "t"}]}]),
                ("GET", "followers_count", [{"followers_count": 42, "media_count": 7}]))
    monkeypatch.setattr(promo_channels, "_http", http)

    async def scenario(app, c):
        app.promo_channels = channels()
        ids = await plan_week(app)
        await posted(app, ids[1], {"instagram": {"id": "m1", "url": "https://www.instagram.com/reel/x/"}},
                     NOW - timedelta(days=1, hours=1))
        assert await promo_insights.collect(app, NOW) == 1
        row = (await metrics(app, ids[1]))[("instagram", "1d")]
        data = json.loads(row.data)
        assert row.status == "ok" and data["metrics"] == {"views": 135, "ig_reels_avg_watch_time": 5564}
        assert data["comments"] == [{"text": "lol same", "likes": 2, "at": "t"}] and data["account"]["followers_count"] == 42
        asked = [x[1] for x in http.calls if "/insights?" in x[1]]
        assert len(asked) == 2 and "reels_skip_rate" in asked[0] and "reels_skip_rate" not in asked[1]
        assert await promo_insights.collect(app, NOW) == 0                  # taken: not asked again
        async with app.db.session() as s:                                     # a throwaway test post: nothing
            post = await s.get(PromoPost, ids[0])
            post.topic = "TEST video"
            await s.commit()
        await posted(app, ids[0], {"instagram": {"id": "m9"}}, NOW - timedelta(days=1, hours=1))
        assert await promo_insights.collect(app, NOW) == 0

    run(tmp_path, scenario)


def test_tiktok_private_posts_and_a_missing_permission_are_noted_not_retried(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)
    http = Http(("POST", "/v2/video/query/", [{"data": {"videos": [{"id": "7302", "view_count": 900, "like_count": 30,
                                                                    "comment_count": 2, "share_count": 5}]},
                                               "error": {"code": "ok"}}]))
    monkeypatch.setattr(promo_channels, "_http", http)

    async def scenario(app, c):
        app.promo_channels = channels()
        await tiktok_login(app, "user.info.basic,video.publish")
        ids = await plan_week(app)
        at = NOW - timedelta(days=1, hours=1)
        await posted(app, ids[0], {"tiktok": {"id": "v_pub_file~x", "publish_id": "v_pub_file~x",
                                              "note": "posted as SELF_ONLY (the app isn't audited yet)"}}, at)
        await posted(app, ids[1], {"tiktok": {"id": "7301"}}, at)
        await posted(app, ids[2], {"instagram": {"manual": True}}, at)
        await promo_insights.collect(app, NOW)
        assert (await metrics(app, ids[0]))[("tiktok", "1d")].status == "private"
        missing = (await metrics(app, ids[1]))[("tiktok", "1d")]
        assert missing.status == "unavailable" and "video.list" in missing.error
        manual = (await metrics(app, ids[2]))[("instagram", "1d")]
        assert manual.status == "unavailable" and "by hand" in manual.error
        assert not http.calls                                              # nobody was asked
        assert await promo_insights.collect(app, NOW + timedelta(hours=3)) == 0   # and they aren't asked again
        # the permission came (connected again with video.list): the next post gets its numbers
        await tiktok_login(app, "user.info.basic,video.publish,video.list")
        await posted(app, ids[3], {"tiktok": {"id": "7302"}}, at)
        await promo_insights.collect(app, NOW)
        row = (await metrics(app, ids[3]))[("tiktok", "1d")]
        assert row.status == "ok" and json.loads(row.data)["metrics"]["view_count"] == 900
        body = json.loads(http.calls[0][2])
        assert body == {"filters": {"video_ids": ["7302"]}} and "view_count" in http.calls[0][1]
        assert len(http.calls) == 1                                        # no user.info.stats: no account call

    run(tmp_path, scenario)


def test_a_failing_platform_is_retried_and_never_holds_up_the_other(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)
    http = Http(("GET", "/insights?", [ChannelError("timed out"), {"data": [{"name": "views", "values": [{"value": 50}]}]}]),
                ("GET", "/comments?", [{"data": []}]), ("GET", "followers_count", [{}]))
    monkeypatch.setattr(promo_channels, "_http", http)

    async def scenario(app, c):
        app.promo_channels = channels()
        await tiktok_login(app)
        ids = await plan_week(app)
        await posted(app, ids[1], {"instagram": {"id": "m1"}, "tiktok": {"id": "v_pub", "note": "posted as SELF_ONLY"}},
                     NOW - timedelta(days=3, hours=1))
        await promo_insights.collect(app, NOW)
        rows = await metrics(app, ids[1])
        assert rows[("instagram", "3d")].status == "error" and rows[("instagram", "3d")].tries == 1
        assert rows[("tiktok", "3d")].status == "private"
        calls = len(http.calls)
        await promo_insights.collect(app, NOW + timedelta(minutes=10))     # too early for the next try
        assert len(http.calls) == calls
        await promo_insights.collect(app, NOW + timedelta(hours=2))
        assert (await metrics(app, ids[1]))[("instagram", "3d")].status == "ok"

    run(tmp_path, scenario)


async def add_numbers(app, post_id, platform, stage, metrics_, comments=None):
    async with app.db.session() as s:
        s.add(PromoMetric(post_id=post_id, platform=platform, stage=stage, status="ok",
                          data=json.dumps({"metrics": metrics_, "comments": comments or []})))
        await s.commit()


def test_a_maker_reads_everything_about_our_posts_while_it_works(tmp_path, monkeypatch):
    """Owner's wish 2026-12-15: every maker reads the whole pipeline itself - posts, revisions, numbers, comments,
    website visits / Play taps and signups per day, any revision's files, the platforms - with its own key, only while
    its revision is being made, never through nginx, no secrets and no player in it."""
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)
    http = Http(("GET", "/17841/insights?", [{"data": [{"name": "follower_count", "values": [{"value": 3}]}]}]))
    monkeypatch.setattr(promo_channels, "_http", http)

    async def scenario(app, c):
        await admin(app, c)
        app.promo_channels = channels()
        ids = await ready_posts(app, c)                                    # ids[0] carousel, ids[1] video, both ready
        await posted(app, ids[1], {"instagram": {"id": "m1", "url": "https://www.instagram.com/reel/x/"}}, NOW)
        await add_numbers(app, ids[1], "instagram", "1d", {"views": 135, "reels_skip_rate": 56.5},
                          [{"text": "lol same", "likes": 2, "at": "t"}])
        async with app.db.session() as s:
            s.add(WebEvent(at=NOW, kind="visit", source="instagram", visitor="a"))
            s.add(WebEvent(at=NOW, kind="visit", source="instagram", visitor="a"))
            s.add(WebEvent(at=NOW, kind="play", source="instagram", visitor="a"))
            await s.commit()
        job = await next_job(c)                                            # a running maker
        rid, key = job["revision_id"], {"Authorization": f"Bearer {job['key']}"}
        r = await c.post(f"/api/promo-worker/revisions/{rid}/kb", headers=key)
        assert r.status_code == 200
        path = tmp_path / "kb.sqlite"
        path.write_bytes(await r.get_data())
        kb = sqlite3.connect(path)
        q = lambda sql: kb.execute(sql).fetchall()  # noqa: E731
        assert q(f"SELECT kind, status, instagram_url FROM posts WHERE id = {ids[1]}") == [
            ("video", "posted", "https://www.instagram.com/reel/x/")]
        assert q(f"SELECT views, reels_skip_rate FROM metrics WHERE post_id = {ids[1]} AND stage = '1d'") == [(135.0, 56.5)]
        assert q("SELECT post_id, text, likes FROM comments") == [(ids[1], "lol same", 2)]
        assert q("SELECT source, visits, unique_visitors, play_taps FROM web_daily") == [("instagram", 2, 1, 1)]
        assert q("SELECT SUM(signups) FROM signups_daily")[0][0] >= 1
        assert q("SELECT caption FROM revisions WHERE status = 'ready' LIMIT 1")[0][0] == "Phone down. Hit the gas."
        assert len(q("SELECT * FROM about")) > 10
        tables = {n for (n,) in q("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")}
        assert tables == {"about", "posts", "revisions", "metrics", "comments", "web_events", "web_daily", "signups_daily"}
        async with app.db.session() as s:                                  # nobody's address, token or secret
            emails = [u.email for u in await s.scalars(select(User)) if u.email]
        blob = path.read_bytes()
        assert emails and not any(e.encode() in blob for e in emails) and TOKEN.encode() not in blob
        # any revision's files
        async with app.db.session() as s:
            rev = (await promo.current_revision(s, await s.get(PromoPost, ids[1]))).id
        r = await c.post(f"/api/promo-worker/revisions/{rid}/files/{rev}/0", headers=key)
        assert r.status_code == 200 and await r.get_data() == fake_mp4()
        assert (await c.post(f"/api/promo-worker/revisions/{rid}/files/{rev}/5", headers=key)).status_code == 404
        # the platforms, read only, with the server's token
        ask = {"platform": "instagram", "method": "GET", "path": "me/insights", "params": {"metric": "follower_count"}}
        r = await c.post(f"/api/promo-worker/revisions/{rid}/api", headers=key, json=ask)
        assert (await r.get_json())["data"]["data"][0]["values"][0]["value"] == 3
        assert "/17841/insights?" in http.calls[-1][1] and "access_token=EAA-system-token" in http.calls[-1][1]
        r = await c.post(f"/api/promo-worker/revisions/{rid}/api", headers=key, json={**ask, "method": "POST"})
        assert "only GET" in (await r.get_json())["error"]
        r = await c.post(f"/api/promo-worker/revisions/{rid}/api", headers=key, json={**ask, "params": {"access_token": "x"}})
        assert "isn't allowed" in (await r.get_json())["error"]
        # only its own key, never through nginx, never the worker's token
        for headers in ({**key, "X-Real-IP": "1.2.3.4"}, WORKER, {"Authorization": f"Bearer {promo.job_key(TOKEN, rid + 1)}"}):
            assert (await c.post(f"/api/promo-worker/revisions/{rid}/kb", headers=headers)).status_code == 404
        # done: its key ends with it
        await deliver(c, job)
        assert (await c.post(f"/api/promo-worker/revisions/{rid}/kb", headers=key)).status_code == 404

    run(tmp_path, scenario)


def test_a_platforms_refusal_reads_as_its_own_words():
    """Report #80: the admin app showed "ChannelError: HTTP" - the reason stayed in a cut-off JSON."""
    meta = ('{"error":{"message":"Application request limit reached","type":"OAuthException","code":4,'
            '"error_subcode":2207051,"error_user_title":"Action blocked","error_user_msg":"Try again later."}}')
    assert promo_channels.platform_message(meta) == ("Action blocked - Try again later. - Application request limit reached "
                                                     "(code 4, error_subcode 2207051)")
    assert promo_channels.platform_message('{"error":{"code":"ok","message":""}}') == '{"error":{"code":"ok","message":""}}'
    assert promo_channels.platform_message("<html>Bad Gateway</html>") == "<html>Bad Gateway</html>"

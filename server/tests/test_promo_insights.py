"""The platforms' numbers of posted promo posts, Fable's analyses and the playbook (server/promo_insights.py)."""
import json
from datetime import datetime, timedelta

from sqlalchemy import select

from .. import db, promo, promo_channels, promo_insights
from ..db import PromoAnalysis, PromoMetric, PromoPost, PromoProposal, PromoRevision, PromoRule, utcnow
from ..promo_channels import ChannelError
from .test_promo import TOKEN, WORKER, Http, admin, deliver, fake_mp4, next_job, plan_week, ready_posts, tick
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


def test_a_failing_platform_is_retried_and_never_holds_up_the_analysis(tmp_path, monkeypatch):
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
        await tick(app, NOW + timedelta(minutes=10))
        async with app.db.session() as s:
            assert not list(await s.scalars(select(PromoAnalysis)))       # no numbers yet: nothing to analyze
        await promo_insights.collect(app, NOW + timedelta(hours=2))
        assert (await metrics(app, ids[1]))[("instagram", "3d")].status == "ok"
        await tick(app, NOW + timedelta(hours=2))                          # TikTok private doesn't hold it up
        async with app.db.session() as s:
            assert [a.post_id for a in await s.scalars(select(PromoAnalysis))] == [ids[1]]
        await tick(app, NOW + timedelta(hours=3))                          # once
        async with app.db.session() as s:
            assert len(list(await s.scalars(select(PromoAnalysis)))) == 1

    run(tmp_path, scenario)


async def add_numbers(app, post_id, platform, stage, metrics_, comments=None):
    async with app.db.session() as s:
        s.add(PromoMetric(post_id=post_id, platform=platform, stage=stage, status="ok",
                          data=json.dumps({"metrics": metrics_, "comments": comments or []})))
        await s.commit()


def test_fable_analyzes_through_the_worker_and_the_admin_approves_the_playbook(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)
    http = Http(("GET", "/17841/insights?", [{"data": [{"name": "follower_count", "values": [{"value": 3}]}]}]))
    monkeypatch.setattr(promo_channels, "_http", http)

    async def scenario(app, c):
        boss = await admin(app, c)
        app.promo_channels = channels()
        ids = await ready_posts(app, c)                                    # ids[0] carousel, ids[1] video, both ready
        now = utcnow()
        await posted(app, ids[1], {"instagram": {"id": "m1", "url": "https://www.instagram.com/reel/x/"}},
                     now - timedelta(days=3, hours=1))
        await posted(app, ids[0], {"instagram": {"id": "m0"}}, now - timedelta(days=9))     # too old for an analysis
        await add_numbers(app, ids[1], "instagram", "3d", {"views": 135, "reels_skip_rate": 56},
                          [{"text": "lol same", "likes": 2}])
        await add_numbers(app, ids[0], "instagram", "3d", {"views": 300})
        await tick(app, now)
        # an old worker never gets an analysis; a new one gets it first, with every number we have
        r = await c.post("/api/promo-worker/next", headers=WORKER, json={"claude": True, "max": 2})
        old = await r.get_json()
        assert old["job"] is not None and not old.get("analysis")
        r = await c.post("/api/promo-worker/next", headers=WORKER, json={"claude": True, "max": 2, "analyses": True})
        a = (await r.get_json())["analysis"]
        assert a["post"]["id"] == ids[1] and a["post"]["media"][0]["kind"] == "video" and a["report_lang"] == "de"
        assert a["numbers"]["instagram"]["3d"]["metrics"]["reels_skip_rate"] == 56
        assert a["numbers"]["instagram"]["3d"]["comments"][0]["text"] == "lol same"
        assert [h["id"] for h in a["history"]] == [ids[0]] and a["history"][0]["numbers"]["instagram"]["metrics"]["views"] == 300
        assert a["playbook"] == {"version": 0, "rules": []} and a["api"]["platforms"] == ["instagram", "tiktok"]
        assert a["api_token"] and a["post"]["playbook"] == {"version": 0, "rules": []}
        assert a["history"][0]["playbook"] == {"version": 0, "rule_ids": []}
        r = await c.post("/api/promo-worker/next", headers=WORKER, json={"claude": True, "max": 2, "analyses": True})
        assert (await r.get_json())["job"] is None                         # two running: the worker is full
        # it looks at the video
        r = await c.post(f"/api/promo-worker/analyses/{a['id']}/media/0", headers=WORKER)
        assert r.status_code == 200 and await r.get_data() == fake_mp4()
        # and asks Instagram for more itself - read only, with its own key, never through nginx
        key = {"Authorization": f"Bearer {a['api_token']}"}
        ask = {"platform": "instagram", "method": "GET", "path": "me/insights", "params": {"metric": "follower_count", "period": "day"}}
        r = await c.post(f"/api/promo-worker/analyses/{a['id']}/api", headers=key, json=ask)
        assert (await r.get_json())["data"]["data"][0]["values"][0]["value"] == 3
        assert "/17841/insights?" in http.calls[-1][1] and "access_token=EAA-system-token" in http.calls[-1][1]
        r = await c.post(f"/api/promo-worker/analyses/{a['id']}/api", headers=key, json={**ask, "method": "POST"})
        assert "only GET" in (await r.get_json())["error"]
        r = await c.post(f"/api/promo-worker/analyses/{a['id']}/api", headers=key,
                         json={**ask, "params": {"access_token": "mine"}})
        assert "isn't allowed" in (await r.get_json())["error"]
        r = await c.post(f"/api/promo-worker/analyses/{a['id']}/api", headers={**key, "X-Real-IP": "1.2.3.4"}, json=ask)
        assert r.status_code == 404
        r = await c.post(f"/api/promo-worker/analyses/{a['id']}/api", headers=WORKER, json=ask)
        assert r.status_code == 404                                        # the worker's token isn't its key
        # the answer: proposals without evidence / sources are dropped and named
        first = await boss.req("get", "/api/admin/alerts")
        proposals = [
            {"op": "add", "kind": "rule", "text": "Videos 15-20 s long.", "why": "Skip rate 56 %",
             "evidence": [f"post {ids[1]}: avg watch 5.6 s of 30 s"]},
            {"op": "add", "kind": "experiment", "text": "Next 2 videos: hook text in the first frame, 8 words max.",
             "why": "Meta: skip rate = first 3 s", "sources": ["https://developers.facebook.com/blog/post/2025/12/03/x/"]},
            {"op": "add", "kind": "rule", "text": "Always use red.", "why": "feels right"},
            {"op": "change", "rule_id": 999, "text": "x", "evidence": ["y"]},
        ]
        r = await c.post(f"/api/promo-worker/analyses/{a['id']}/done", headers=WORKER,
                         json={"report": "## Snooze\nZu lang.", "proposals": proposals,
                               "usage": {"tokens": 5000, "models": {"claude-fable-5-1": {"output": 900}}}})
        assert await r.get_json() == {"ok": True, "proposals": 2, "dropped": 2}
        r = await c.post(f"/api/promo-worker/analyses/{a['id']}/api", headers=key, json=ask)
        assert r.status_code == 404                                        # its key ended with it
        alerts = (await boss.req("get", f"/api/admin/alerts?since={first['now']}"))["alerts"]
        done = next(x for x in alerts if x["id"] == f"promo-analysis-{a['id']}")
        assert done["tab"] == "promo" and "2 proposal(s)" in done["text"]
        learn = await boss.req("get", "/api/admin/promo/learn")
        assert learn["open"] == 2 and learn["rules"] == []
        report = learn["analyses"][0]
        assert report["status"] == "done" and "Always use red" in report["report"] and report["usage"]["tokens"] == 5000
        assert report["numbers"]["instagram"]["metrics"]["views"] == 135
        rule_prop, exp_prop = sorted(learn["proposals"], key=lambda p: p["id"])
        assert rule_prop["post"]["id"] == ids[1] and rule_prop["evidence"] and exp_prop["sources"]
        # the admin approves one (in their own words) and rejects the other
        res = await boss.req("post", f"/api/admin/promo/proposals/{rule_prop['id']}",
                             json={"decision": "approve", "text": "Videos 15-20 s, end card 3 s."})
        assert [r_["text"] for r_ in res["rules"]] == ["Videos 15-20 s, end card 3 s."]
        await boss.req("post", f"/api/admin/promo/proposals/{exp_prop['id']}", json={"decision": "reject"})
        await boss.req("post", f"/api/admin/promo/proposals/{exp_prop['id']}", json={"decision": "approve"}, status=409)
        rule_id = res["rules"][0]["id"]
        # every following job carries the playbook
        await deliver(c, old["job"])
        job = await next_job(c)
        assert job["playbook"] == [{"id": rule_id, "kind": "rule", "text": "Videos 15-20 s, end card 3 s."}]
        assert job["playbook_version"] == 1
        # change / remove proposals act on the rule; one whose rule is gone is stale
        async with app.db.session() as s:
            for op, text in (("change", "Videos 12-18 s."), ("remove", ""), ("change", "too late")):
                s.add(PromoProposal(analysis_id=a["id"], op=op, rule_id=rule_id, kind="rule", text=text,
                                    evidence=json.dumps(["x"])))
            await s.commit()
            props = [p.id for p in await s.scalars(select(PromoProposal).where(PromoProposal.status == "open")
                                                   .order_by(PromoProposal.id))]
        res = await boss.req("post", f"/api/admin/promo/proposals/{props[0]}", json={"decision": "approve"})
        assert res["rules"][0]["text"] == "Videos 12-18 s."
        res = await boss.req("post", f"/api/admin/promo/proposals/{props[1]}", json={"decision": "approve"})
        assert res["rules"] == []
        res = await boss.req("post", f"/api/admin/promo/proposals/{props[2]}", json={"decision": "approve"})
        assert res["proposal"]["status"] == "stale"
        # the post shows its numbers and its analysis
        p = (await boss.req("get", f"/api/admin/promo/{ids[1]}"))["post"]
        assert p["numbers"]["instagram"]["metrics"]["views"] == 135 and p["analysis"]["status"] == "done"

    run(tmp_path, scenario)


def test_the_analyst_knows_which_playbook_made_a_post(tmp_path, monkeypatch):
    """Owner's wish 2026-12-15: every change raises the playbook's version; a revision keeps the version and the rules
    its maker got (also when it resumes after a requeue), and the analyst sees them for the post and its history."""
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)

    async def scenario(app, c):
        boss = await admin(app, c)
        app.promo_channels = channels()
        ids = await plan_week(app)
        async with app.db.session() as s:
            assert await promo_insights.playbook_now(s) == {"version": 0, "rules": []}
            a0 = PromoAnalysis(post_id=ids[0], status="done")
            s.add(a0)
            await s.flush()
            for op, text in (("add", "Hook text in frame 0."), ("change", "Hook text in frame 0, 6 words max.")):
                s.add(PromoProposal(analysis_id=a0.id, op=op, kind="rule", text=text, evidence=json.dumps(["x"])))
            await s.commit()
            add, change = [p.id for p in await s.scalars(select(PromoProposal).order_by(PromoProposal.id))]
        res = await boss.req("post", f"/api/admin/promo/proposals/{add}", json={"decision": "approve"})
        rule_id = res["rules"][0]["id"]
        first = await next_job(c)
        assert first["playbook_version"] == 1
        assert first["playbook"] == [{"id": rule_id, "kind": "rule", "text": "Hook text in frame 0."}]
        # the worker had to stop it; meanwhile the rule changes - the resumed job keeps what its maker started with
        r = await c.post(f"/api/promo-worker/revisions/{first['revision_id']}/requeue", headers=WORKER, json={"reason": "memory"})
        assert r.status_code == 200
        async with app.db.session() as s:
            (await s.get(PromoProposal, change)).rule_id = rule_id
            await s.commit()
        await boss.req("post", f"/api/admin/promo/proposals/{change}", json={"decision": "approve"})
        again = await next_job(c)
        assert again["revision_id"] == first["revision_id"] and again["playbook_version"] == 1
        assert again["playbook"] == first["playbook"]
        await deliver(c, again)
        second = await next_job(c)
        assert second["playbook_version"] == 2 and second["playbook"][0]["text"] == "Hook text in frame 0, 6 words max."
        await deliver(c, second)
        now = utcnow()
        await posted(app, first["post"]["id"], {"instagram": {"id": "m1"}}, now - timedelta(days=3))
        await posted(app, second["post"]["id"], {"instagram": {"id": "m2"}}, now - timedelta(days=2))
        # removing the rule is version 3 (removing it twice changes nothing)
        await boss.req("delete", f"/api/admin/promo/rules/{rule_id}")
        await boss.req("delete", f"/api/admin/promo/rules/{rule_id}")
        async with app.db.session() as s:
            a = PromoAnalysis(post_id=first["post"]["id"])
            s.add(a)
            await s.flush()
            job = await promo_insights.job_json(s, app, a, await s.get(PromoPost, first["post"]["id"]))
        assert job["post"]["playbook"] == {"version": 1, "rules": first["playbook"]}
        assert [(h["id"], h["playbook"]) for h in job["history"]] == [(second["post"]["id"], {"version": 2, "rule_ids": [rule_id]})]
        assert job["playbook"] == {"version": 3, "rules": []}

    run(tmp_path, scenario)


def test_old_revisions_get_the_empty_playbook_only_when_certain(tmp_path, monkeypatch):
    """The migration of 2026-12-15: rules from before are version 1; a revision finished before the first rule was
    made with the empty playbook (version 0), the others stay unknown."""
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)

    async def scenario(app, c):
        ids = await plan_week(app)
        t0 = datetime(2026, 12, 14, 20, 0)
        async with app.db.session() as s:
            revs = list(await s.scalars(select(PromoRevision).order_by(PromoRevision.id)))
            revs[0].finished_at, revs[1].finished_at = t0, t0 + timedelta(hours=1)
            s.add(PromoRule(kind="rule", text="Old rule.", created_at=t0 + timedelta(minutes=30)))
            await s.commit()
        async with app.db.engine.begin() as conn:
            await conn.exec_driver_sql("DELETE FROM config WHERE key = 'promo_playbook_version'")
            await conn.run_sync(db._promo_playbook_versions)
            await conn.run_sync(db._promo_playbook_versions)                 # once only
        async with app.db.session() as s:
            revs = list(await s.scalars(select(PromoRevision).order_by(PromoRevision.id)))
            assert [promo_insights.made_with(r) for r in revs[:3]] == [{"version": 0, "rules": []}, None, None]
            assert await promo_insights.playbook_now(s) == {"version": 1, "rules": [
                {"id": (await s.scalar(select(PromoRule.id))), "kind": "rule", "text": "Old rule."}]}
        assert len(ids) == len(revs)

    run(tmp_path, scenario)


def test_analyses_by_hand_dead_ones_fail_failed_ones_try_again(tmp_path, monkeypatch):
    monkeypatch.setenv("PROMO_WORKER_TOKEN", TOKEN)
    monkeypatch.setattr(promo_channels, "_http", Http(("GET", "/insights?", [{"data": []}]),
                                                      ("GET", "/comments?", [{"data": []}]), ("GET", "followers_count", [{}])))

    async def scenario(app, c):
        boss = await admin(app, c)
        app.promo_channels = channels()
        ids = await plan_week(app)
        await boss.req("post", f"/api/admin/promo/{ids[1]}/analyze", status=409)          # not posted
        await posted(app, ids[1], {"instagram": {"id": "m1"}}, utcnow() - timedelta(hours=5))
        res = await boss.req("post", f"/api/admin/promo/{ids[1]}/analyze")
        assert (await metrics(app, ids[1]))[("instagram", "now")].status == "ok"           # fresh numbers first
        await boss.req("post", f"/api/admin/promo/{ids[1]}/analyze", status=409)          # one at a time
        nxt = lambda: c.post("/api/promo-worker/next", headers=WORKER, json={"claude": True, "max": 2, "analyses": True})
        a = (await (await nxt()).get_json())["analysis"]
        assert a["id"] == res["analysis_id"]
        r = await c.post("/api/promo-worker/reset", headers=WORKER)                       # the worker restarted
        assert (await r.get_json())["requeued"] == 1
        a = (await (await nxt()).get_json())["analysis"]
        async with app.db.session() as s:                                                  # it died meanwhile
            row = await s.get(PromoAnalysis, a["id"])
            row.claimed_at = utcnow() - timedelta(hours=promo.STALE_HOURS + 1)
            await s.commit()
        later = utcnow()
        await tick(app, later)
        async with app.db.session() as s:
            row = await s.get(PromoAnalysis, a["id"])
            assert row.status == "failed" and not row.api_token
        await tick(app, later + promo.AUTO_RETRY_AFTER + timedelta(minutes=1))
        async with app.db.session() as s:
            row = await s.get(PromoAnalysis, a["id"])
            assert row.status == "queued" and row.tries == 1
        a = (await (await nxt()).get_json())["analysis"]
        r = await c.post(f"/api/promo-worker/analyses/{a['id']}/fail", headers=WORKER, json={"error": "no JSON"})
        assert r.status_code == 200
        first = await boss.req("get", "/api/admin/alerts")
        async with app.db.session() as s:                                                  # out of tries: the admin hears it
            row = await s.get(PromoAnalysis, a["id"])
            row.tries, row.finished_at = promo.AUTO_RETRIES, utcnow() + timedelta(seconds=5)
            await s.commit()
        alerts = (await boss.req("get", f"/api/admin/alerts?since={first['now']}"))["alerts"]
        assert any(x["id"] == f"promo-analysis-failed-{a['id']}" and "no JSON" in x["text"] for x in alerts)

    run(tmp_path, scenario)

"""The page /tiktok: connecting the app's TikTok account (server/tiktok_connect.py)."""
from urllib.parse import parse_qs, urlparse

from .. import promo, promo_channels
from .test_promo import Http, admin
from .test_social import run


def test_connect_stores_tokens_and_the_account(tmp_path, monkeypatch):
    http = Http(("POST", "oauth/token", [{"access_token": "A1", "expires_in": 86400, "refresh_token": "R1"}]),
                ("GET", "user/info", [{"data": {"user": {"display_name": "Momentum", "avatar_url": "https://x/a.jpg"}},
                                       "error": {"code": "ok"}}]))
    monkeypatch.setattr(promo_channels, "_http", http)
    import server.tiktok_connect as tc
    monkeypatch.setattr(tc, "_http", http)

    async def scenario(app, c):
        assert "Mit TikTok" in await (await c.get("/tiktok")).get_data(as_text=True)
        boss = await admin(app, c)
        app.promo_channels = {"tiktok": promo_channels.TikTok("sbkey", "secret", "")}
        st = await boss.req("get", "/api/admin/tiktok")
        assert st["configured"] and not st["connected"]
        url = (await boss.req("post", "/api/admin/tiktok/start"))["url"]
        q = parse_qs(urlparse(url).query)
        assert q["client_key"] == ["sbkey"] and q["redirect_uri"][0].endswith("/tiktok")
        assert "video.publish" in q["scope"][0]
        await boss.req("post", "/api/admin/tiktok/connect", json={"code": "c1", "state": "forged"}, status=400)
        await boss.req("post", "/api/admin/tiktok/connect", json={"code": "c1", "state": q["state"][0]}, status=400)  # used up
        q = parse_qs(urlparse((await boss.req("post", "/api/admin/tiktok/start"))["url"]).query)
        r = await boss.req("post", "/api/admin/tiktok/connect", json={"code": "c1", "state": q["state"][0]})
        assert r["user"]["display_name"] == "Momentum"
        st = await boss.req("get", "/api/admin/tiktok")
        assert st["connected"] and st["user"]["display_name"] == "Momentum"
        async with app.db.session() as s:
            assert await promo._config(s, "promo_tt_refresh") == "R1"
            assert await promo._config(s, "promo_tt_access") == "A1"
        form = http.form("oauth/token")[0]
        assert form["grant_type"] == ["authorization_code"] and form["code"] == ["c1"]
        await boss.req("post", "/api/admin/tiktok/disconnect")
        assert not (await boss.req("get", "/api/admin/tiktok"))["connected"]

    run(tmp_path, scenario)


def test_tiktok_endpoints_need_an_admin_and_keys(tmp_path):
    async def scenario(app, c):
        assert (await c.get("/api/admin/tiktok")).status_code == 401
        boss = await admin(app, c)
        app.promo_channels = {"tiktok": promo_channels.TikTok("", "", "")}
        assert not (await boss.req("get", "/api/admin/tiktok"))["configured"]
        await boss.req("post", "/api/admin/tiktok/start", status=404)

    run(tmp_path, scenario)

"""Visits of the welcome page and taps on its Google Play button, with where people came from (server/webstats.py)."""
from urllib.parse import parse_qs, urlsplit

from sqlalchemy import select

from .. import webstats
from ..db import WebEvent
from .test_promo import admin
from .test_social import run

PHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"
IG_APP = PHONE + " Instagram 360.0.0.30.109 (iPhone15,2; iOS 18_1; de_DE)"
TT_APP = PHONE + " musical_ly_37.5.0 JsSdk/2.0 NetType/WIFI Channel/App Store ByteLocale/de"


async def events(app):
    async with app.db.session() as s:
        return [(e.kind, e.source, e.ref_host) for e in await s.scalars(select(WebEvent).order_by(WebEvent.id))]


def test_the_source_comes_from_the_link_the_in_app_browser_or_the_referrer():
    assert webstats.source_of("ig", "", PHONE) == "instagram"
    assert webstats.source_of("tt", "", PHONE) == "tiktok"
    assert webstats.source_of("", "", IG_APP) == "instagram"
    assert webstats.source_of("", "", TT_APP) == "tiktok"
    assert webstats.source_of("", "https://l.instagram.com/?u=x", PHONE) == "instagram"
    assert webstats.source_of("", "https://www.google.de/", PHONE) == "google"
    assert webstats.source_of("", "https://news.ycombinator.com/", PHONE) == "other"
    assert webstats.source_of("", "", PHONE) == "direct"
    assert webstats.source_of("", "https://momentum.mal-zeta.de/legal", PHONE) == "direct"     # our own pages
    assert webstats.source_of("", "", PHONE, fbclid=True) == "instagram"                       # Meta's click id


def test_visits_and_play_taps_are_stored_each_with_its_source(tmp_path):
    async def scenario(app, c):
        r = await c.get("/ig", headers={"User-Agent": PHONE, "X-Real-IP": "203.0.113.5"})
        page = await r.get_data(as_text=True)
        assert r.status_code == 200 and 'href="/go/play?src=instagram"' in page          # the button keeps the source
        await c.get("/ig", headers={"User-Agent": PHONE, "X-Real-IP": "203.0.113.5"})   # a reload: not a new visit
        await c.get("/tt", headers={"User-Agent": PHONE, "X-Real-IP": "198.51.100.7"})
        await c.get("/", headers={"User-Agent": PHONE, "X-Real-IP": "198.51.100.8", "Referer": "https://www.google.com/"})
        await c.get("/", headers={"User-Agent": "facebookexternalhit/1.1", "X-Real-IP": "31.13.0.1"})   # link preview
        # the bio link as Instagram hands it out, opened in another browser (owner's copy 2026-12-14)
        r = await c.get("/?utm_source=ig&utm_medium=social&utm_content=link_in_bio&fbclid=PAb21jcAWNLb",
                        headers={"User-Agent": PHONE, "X-Real-IP": "192.0.2.9"})
        assert 'href="/go/play?src=instagram"' in await r.get_data(as_text=True)
        r = await c.get("/?utm_source%3Dig%26utm_medium%3Dsocial%26fbclid%3DPAb", headers={"User-Agent": "curl/8"})
        assert 'href="/go/play?src=instagram"' in await r.get_data(as_text=True)           # URL-encoded as a whole
        r = await c.get("/go/play?src=instagram", headers={"User-Agent": PHONE, "X-Real-IP": "203.0.113.5"})
        assert r.status_code == 302
        target = urlsplit(r.headers["Location"])
        assert target.netloc == "play.google.com"
        assert parse_qs(parse_qs(target.query)["referrer"][0])["utm_source"] == ["instagram"]
        await c.get("/go/play?src=instagram", headers={"User-Agent": PHONE, "X-Real-IP": "203.0.113.5"})  # double tap
        await c.get("/go/play?src=nonsense", headers={"User-Agent": TT_APP, "X-Real-IP": "198.51.100.7"})
        assert await events(app) == [("visit", "instagram", ""), ("visit", "tiktok", ""), ("visit", "google", "www.google.com"),
                                     ("visit", "instagram", ""), ("play", "instagram", ""), ("play", "tiktok", "")]
        # the admin sees it per day and source
        boss = await admin(app, c)
        res = await boss.req("get", "/api/admin/web?days=7")
        assert res["links"]["instagram"].endswith("/ig") and res["links"]["tiktok"].endswith("/tt")
        today = res["totals"]["today"]
        assert today["visits"] == 4 and today["visitors"] == 4 and today["play"] == 2
        assert today["sources"]["instagram"] == {"visits": 2, "visitors": 2, "play": 1, "play_visitors": 1}
        assert today["sources"]["tiktok"]["play"] == 1 and today["rate"] == 50.0
        assert len(res["days"]) == 7 and res["days"][0]["visits"] == 4 and res["days"][1]["visits"] == 0
        assert res["referrers"] == [["www.google.com", 1]]
        anon = await c.get("/api/admin/web")
        assert anon.status_code == 401

    run(tmp_path, scenario)

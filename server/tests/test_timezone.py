"""The player's time zone follows the phone until they pick one; the daily limit starts over at 0:00 Berlin for everyone."""
from datetime import datetime, timedelta, timezone

from .. import limits
from .test_social import run, user


def test_the_time_zone_follows_the_phone_until_the_player_picks_one(tmp_path):
    async def scenario(app, c):
        ann = await user(c, "ann")

        async def state(tz=None):
            r = await c.get("/api/state", headers={**ann.h, **({"X-Time-Zone": tz} if tz else {})})
            return (await r.get_json())["state"]

        st = await state()                                                  # an old app: sends nothing
        assert st["settings"]["timezone"] == "Europe/Berlin" and st["settings"]["timezone_auto"] is True
        assert (await state("America/New_York"))["settings"]["timezone"] == "America/New_York"
        assert (await state("Mars/Olympus"))["settings"]["timezone"] == "America/New_York"   # unknown: ignored
        await ann.req("put", "/api/settings", json={"timezone": "Asia/Tokyo"})                  # picked by hand
        st = await state("Europe/Paris")
        assert st["settings"]["timezone"] == "Asia/Tokyo" and st["settings"]["timezone_auto"] is False
        r = await c.put("/api/settings", headers={**ann.h, "X-Time-Zone": "Europe/Paris"}, json={"timezone_auto": True})
        assert r.status_code == 200
        st = await state("Europe/Paris")
        assert st["settings"]["timezone"] == "Europe/Paris" and st["settings"]["timezone_auto"] is True

    run(tmp_path, scenario)


def test_the_limit_says_when_it_starts_over_at_berlin_midnight(tmp_path):
    async def scenario(app, c):
        ann = await user(c, "ann")
        r = await c.get("/api/state", headers={**ann.h, "X-Time-Zone": "America/Los_Angeles"})
        lim = (await r.get_json())["state"]["limit"]
        resets = datetime.fromisoformat(lim["resets_at"].removesuffix("Z"))
        assert resets == limits.day_bounds(limits.server_day())[1]           # the next 0:00 in Berlin, as UTC
        assert timedelta(0) < resets - datetime.now(timezone.utc).replace(tzinfo=None) <= timedelta(hours=24)
        assert lim["tz"] == "Europe/Berlin"

    run(tmp_path, scenario)

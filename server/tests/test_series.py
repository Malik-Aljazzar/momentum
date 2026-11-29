"""GET /api/momentum/series: the own momentum per day (the Android history widget, server/series.py)."""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from server import series as series_mod
from server.db import Event, User

from .test_social import run, user

BERLIN = ZoneInfo("Europe/Berlin")


def noon(days_ago, tz=BERLIN):
    """An offline tap's time: noon of a past day in the player's zone, as ISO UTC."""
    day = datetime.now(tz).date() - timedelta(days=days_ago)
    return datetime.combine(day, time(12), tz).astimezone(timezone.utc).isoformat()


def days_of(body):
    first = date.fromisoformat(body["from"])
    return [(first + timedelta(days=i)).isoformat() for i in range(len(body["values"]))]


def test_new_player_flat_line_and_ranges(tmp_path):
    async def scenario(app, c):
        ann = await user(c, "ann")
        today = datetime.now(BERLIN).date()
        for rng, days in (("week", 7), ("month", 30), ("year", 365)):
            body = await ann.req("get", f"/api/momentum/series?range={rng}")
            assert body["range"] == rng and body["days"] == days
            assert body["values"] == [0.0] * (days + 1)            # the day before the range is the baseline
            assert body["current"] == 0 and body["change"] == 0 and body["ranked"] is True
            assert body["to"] == today.isoformat()
            assert body["from"] == (today - timedelta(days=days)).isoformat()
            assert body["timezone"] == "Europe/Berlin"
        # no range: the week; an unknown one: 400
        assert (await ann.req("get", "/api/momentum/series"))["days"] == 7
        for bad in ("day", "WEEK", "7", "decade"):
            await ann.req("get", f"/api/momentum/series?range={bad}", status=400)
        r = await c.get("/api/momentum/series")                      # no token
        assert r.status_code == 401
    run(tmp_path, scenario)


def test_taps_across_days_undo_and_lower(tmp_path):
    async def scenario(app, c):
        ann = await user(c, "ann")
        rules = (await ann.req("get", "/api/state"))["state"]["rules"]
        task = next(r for r in rules if r["name"] == "Task done")["id"]          # +100, constant
        scroll = next(r for r in rules if r["name"] == "Doomscrolling")["id"]    # -150, constant
        # offline taps on earlier days (in order, like a phone syncing its queue)
        await ann.req("post", f"/api/rules/{task}/trigger", json={"at": noon(5)})
        await ann.req("post", f"/api/rules/{task}/trigger", json={"at": noon(5)})
        oops = (await ann.req("post", f"/api/rules/{task}/trigger", json={"at": noon(4)}))["event_id"]
        await ann.req("post", f"/api/rules/{scroll}/trigger", json={"at": noon(3)})
        await ann.req("post", f"/api/events/{oops}/undo")                       # undone: as if never tapped
        st = (await ann.req("post", f"/api/rules/{task}/trigger"))["state"]      # today
        assert st["momentum"] == 150

        week = await ann.req("get", "/api/momentum/series?range=week")
        #                      -7   -6   -5     -4     -3    -2    -1    today
        assert week["values"] == [0, 0, 200, 200, 50, 50, 50, 150]
        assert week["current"] == 150 and week["change"] == 150
        month = await ann.req("get", "/api/momentum/series?range=month")
        assert len(month["values"]) == 31 and month["values"][-8:] == week["values"] and set(month["values"][:-6]) == {0}
        assert month["change"] == 150
        year = await ann.req("get", "/api/momentum/series?range=year")
        assert len(year["values"]) == 366 and year["values"][-8:] == week["values"] and year["change"] == 150

        # "lower momentum" in the settings: today's point goes down with it, the days before stay
        st = (await ann.req("post", "/api/momentum/lower", json={"value": 20}))["state"]
        week = await ann.req("get", "/api/momentum/series?range=week")
        assert week["values"][-1] == st["momentum"] == 20 and week["values"][:-1] == [0, 0, 200, 200, 50, 50, 50]
        assert week["change"] == 20
    run(tmp_path, scenario)


def test_free_score_without_the_daily_limit(tmp_path):
    async def scenario(app, c):
        ann = await user(c, "ann")
        rules = (await ann.req("get", "/api/state"))["state"]["rules"]
        task = next(r for r in rules if r["name"] == "Task done")["id"]
        await ann.req("post", f"/api/rules/{task}/trigger", json={"at": noon(2)})    # ranked: +100 (and free +100)
        await ann.req("put", "/api/settings", json={"daily_limit": False})
        await ann.req("post", f"/api/rules/{task}/trigger", json={"at": noon(1)})    # free only: ranked is paused
        st = (await ann.req("post", f"/api/rules/{task}/trigger"))["state"]
        assert st["momentum"] == 300 and st["ranked_momentum"] == 100
        week = await ann.req("get", "/api/momentum/series?range=week")
        assert week["values"][-4:] == [0, 100, 200, 300] and week["ranked"] is False and week["change"] == 300
        # back in the competition: the ranked momentum's line (it stood still meanwhile)
        await ann.req("put", "/api/settings", json={"daily_limit": True})
        week = await ann.req("get", "/api/momentum/series?range=week")
        assert week["values"][-4:] == [0, 100, 100, 100] and week["current"] == 100
    run(tmp_path, scenario)


def test_days_follow_the_players_time_zone(tmp_path):
    async def scenario(app, c):
        ann = await user(c, "ann")
        await ann.req("put", "/api/settings", json={"timezone": "Pacific/Kiritimati"})      # UTC+14
        rules = (await ann.req("get", "/api/state"))["state"]["rules"]
        task = next(r for r in rules if r["name"] == "Task done")["id"]
        kiri = ZoneInfo("Pacific/Kiritimati")
        # 03:00 in Kiritimati two days ago = the day before in UTC (13:00)
        day = datetime.now(kiri).date() - timedelta(days=2)
        at = datetime.combine(day, time(3), kiri).astimezone(timezone.utc)
        assert at.date() == day - timedelta(days=1)
        await ann.req("post", f"/api/rules/{task}/trigger", json={"at": at.isoformat()})
        week = await ann.req("get", "/api/momentum/series?range=week")
        assert week["timezone"] == "Pacific/Kiritimati" and week["to"] == datetime.now(kiri).date().isoformat()
        assert dict(zip(days_of(week), week["values"]))[(day - timedelta(days=1)).isoformat()] == 0
        assert dict(zip(days_of(week), week["values"]))[day.isoformat()] == 100
        # the same tap seen from UTC-11: it was the evening before there
        await ann.req("put", "/api/settings", json={"timezone": "Pacific/Pago_Pago"})
        pago = ZoneInfo("Pacific/Pago_Pago")
        there = at.astimezone(pago).date()
        week = await ann.req("get", "/api/momentum/series?range=week")
        by_day = dict(zip(days_of(week), week["values"]))
        assert by_day[(there - timedelta(days=1)).isoformat()] == 0 and by_day[there.isoformat()] == 100
    run(tmp_path, scenario)


# ---------------------------------------------------------------- the grouped query against a plain reference

NOW = datetime(2026, 11, 29, 10, 30)          # naive UTC


def reference(events, current, tz, days):
    """Value at the end of each day: the current one minus everything that came on later days (row by row)."""
    today = NOW.replace(tzinfo=timezone.utc).astimezone(tz).date()
    first = today - timedelta(days=days - 1)
    out = []
    for k in range(days + 1):
        d = first + timedelta(days=k - 1)
        later = sum(delta for at, delta in events if at.replace(tzinfo=timezone.utc).astimezone(tz).date() > d)
        out.append(max(0.0, current - later))
    return out


def sample_events():
    """A year of events at every time of day, plus some right at Berlin's DST changes (and undone ones)."""
    out = []
    for k in range(400):
        at = NOW - timedelta(minutes=k * (23 * 60 + 17))      # walks through all hours of the day
        out.append((at, float((k * 37) % 300 - 120), float((k * 53) % 200 - 50), k % 9 == 0))
    for change in (datetime(2026, 3, 29, 1), datetime(2026, 10, 25, 1), datetime(2026, 10, 24, 22)):
        for sec in (-1, 0, 1, 1800, -1800):
            out.append((change + timedelta(seconds=sec), 7.0, 3.0, False))
    out.append((datetime(2026, 10, 24, 22, 30), 1000.0, None, False))     # 00:30 CEST on the 25th; free_delta = delta
    return out


def test_grouped_days_match_the_reference_in_many_zones(tmp_path):
    async def scenario(app, c):
        await user(c, "ann")
        evs = sample_events()
        async with app.db.session() as s:
            u = await s.scalar(select(User).where(User.username == "ann"))
            for at, delta, free, undone in evs:
                s.add(Event(user_id=u.id, kind="acc", delta=delta, free_delta=free, momentum_after=0.0,
                            created_at=at, undone=undone))
            ranked_total = sum(d for _, d, _, undone in evs if not undone)
            free_total = sum(d if f is None else f for _, d, f, undone in evs if not undone)
            u.momentum, u.free_score = 50_000.0 + ranked_total, 40_000.0 + free_total
            await s.commit()
            for name in ("Europe/Berlin", "America/New_York", "Asia/Kathmandu", "Australia/Lord_Howe",
                         "Pacific/Kiritimati", "Pacific/Pago_Pago", "UTC"):
                tz = ZoneInfo(name)
                u.settings.timezone = name
                for limit_on in (True, False):
                    u.settings.daily_limit = limit_on
                    rows = [(at, (d if limit_on or f is None else f)) for at, d, f, undone in evs if not undone]
                    current = u.momentum if limit_on else u.free_score
                    for rng, days in series_mod.RANGES.items():
                        got = await series_mod.series(s, u, rng, now=NOW)
                        assert got["values"] == reference(rows, current, tz, days), (name, limit_on, rng)
                        assert got["values"][-1] == current and got["current"] == current
                        assert got["change"] == current - got["values"][0]
    run(tmp_path, scenario)


def test_offset_spans_pin_dst_changes():
    spans = series_mod.offset_spans(BERLIN, datetime(2025, 11, 30), NOW)
    assert spans == [(datetime(2026, 3, 29, 1), 3600), (datetime(2026, 10, 25, 1), 7200), (None, 3600)]
    assert series_mod.offset_spans(ZoneInfo("Asia/Kolkata"), datetime(2025, 11, 30), NOW) == [(None, 19800)]
    # Lord Howe moves by half an hour
    lh = series_mod.offset_spans(ZoneInfo("Australia/Lord_Howe"), datetime(2025, 11, 30), NOW)
    assert [off for _, off in lh] == [39600, 37800, 39600]

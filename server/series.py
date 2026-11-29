"""The own momentum over time: the Android history widget's graph.

    GET /api/momentum/series?range=week|month|year      (default week; anything else: 400)

    {"range": "week", "days": 7, "from": "2026-11-22", "to": "2026-11-29", "timezone": "Europe/Berlin",
     "values": [1200.0, ..., 1530.0], "current": 1530.0, "change": 330.0, "ranked": true}

`values` = the value the player plays with (`service.score`: the ranked momentum, or the free score without the
daily limit) at the end of each day of the player's time zone (`Settings.timezone`), one per day from `from` to
`to` (today): the last 7 / 30 / 365 days plus the day before them as the baseline - days + 1 values. The last one is
the current value, `change` = current - the baseline (what the range added).

Computed backwards from the current value with the events' deltas, one grouped query (sum per local day): every
change of the momentum is an event (taps, automatic taps, the nightly decay, rewards, the report bonus, "lower
momentum", resets); undone ones don't count (undo takes their delta back out of the momentum). The delta column
follows the value: `Event.delta` for the ranked momentum, `free_delta` for the free score (like
`service.events_rows`). Before the first event the line is flat (a new player: the current value every day).
"""
from datetime import date, datetime, time, timedelta, timezone

from quart import g, jsonify, request
from sqlalchemy import case, func, select

from . import service
from .db import Event, utcnow

RANGES = {"week": 7, "month": 30, "year": 365}

_EPOCH = datetime(1970, 1, 1)


def _offset(tz, t):
    """The zone's UTC offset (seconds) at the naive UTC time t."""
    return int(t.replace(tzinfo=timezone.utc).astimezone(tz).utcoffset().total_seconds())


def offset_spans(tz, start, end):
    """The zone's UTC offset between start and end (naive UTC) as [(until, offset)]: `offset` holds before `until`
    (a DST change), the last one's until is None. Walks day by day; a change is pinned down to the second."""
    spans = []
    t, off = start, _offset(tz, start)
    while t < end:
        nxt = min(t + timedelta(days=1), end)
        if _offset(tz, nxt) == off:
            t = nxt
            continue
        lo = int((t - _EPOCH).total_seconds())
        hi = int((nxt - _EPOCH).total_seconds()) + 1
        while hi - lo > 1:                         # off at lo, another offset at hi
            mid = (lo + hi) // 2
            if _offset(tz, _EPOCH + timedelta(seconds=mid)) == off:
                lo = mid
            else:
                hi = mid
        t = _EPOCH + timedelta(seconds=hi)
        spans.append((t, off))
        off = _offset(tz, t)
    spans.append((None, off))
    return spans


def local_day(spans):
    """SQL: an event's day in the player's time zone ('YYYY-MM-DD'), DST included."""
    def shifted(off):
        return func.date(Event.created_at, f"{off:+d} seconds")
    if len(spans) == 1:
        return shifted(spans[0][1])
    return case(*[(Event.created_at < until, shifted(off)) for until, off in spans[:-1]], else_=shifted(spans[-1][1]))


async def series(s, user, rng, now=None):
    days = RANGES[rng]
    tz = service.user_tz(user)
    now = now or utcnow()
    today = service.local_date(now, tz)
    first = today - timedelta(days=days - 1)              # the first day whose changes count
    start = service.to_utc_naive(datetime.combine(first, time.min, tz))
    col = Event.delta if service.ranked(user) else func.coalesce(Event.free_delta, Event.delta)
    day = local_day(offset_spans(tz, start, max(now, start))).label("local_day")
    rows = await s.execute(select(day, func.sum(col)).where(
        Event.user_id == user.id, Event.undone.is_(False), Event.created_at >= start).group_by(day))
    sums = {}
    for d, total in rows.all():
        if d is None:
            continue
        key = min(date.fromisoformat(str(d)[:10]), today)  # (nothing is later than now; if it were: today's)
        sums[key] = sums.get(key, 0.0) + (total or 0.0)
    current = service.score(user)
    values = [0.0] * (days + 1)
    v = current
    for k in range(days, -1, -1):                        # today back to the baseline day
        values[k] = round(max(0.0, v), 6)
        v -= sums.get(first + timedelta(days=k - 1), 0.0)
    return {"range": rng, "days": days, "from": (first - timedelta(days=1)).isoformat(), "to": today.isoformat(),
            "timezone": tz.key, "values": values, "current": current, "change": round(values[-1] - values[0], 6),
            "ranked": service.ranked(user)}


def register(app, authed, ApiError):
    @app.get("/api/momentum/series")
    @authed
    async def momentum_series():
        rng = request.args.get("range") or "week"
        if rng not in RANGES:
            raise ApiError("Unbekannter Zeitraum (week, month oder year)", "Unknown range (week, month or year)")
        await g.s.flush()                                 # the decay / automatic taps the request just caught up
        return jsonify(await series(g.s, g.user, rng))

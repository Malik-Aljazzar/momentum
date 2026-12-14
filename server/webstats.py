"""Visits of the welcome page and taps on its Google Play button, each stored with where the visitor came from
(owner's wish 2026-12-14). The bio links are `/ig` (Instagram) and `/tt` (TikTok); "/" itself takes the platform from
the referrer or the in-app browser (Instagram / TikTok put their name in the user agent), else "direct" / "other".
The page's Play button goes through `/go/play?src=<source>` (stored, then redirected to Google Play with the source as
UTM referrer, so the Play Console attributes installs too).

Privacy: no cookies, no IP stored. `visitor` = a hash of a daily salt + IP + user agent: unique visitors per day,
nobody traceable from one day to the next (the salt is replaced every day). Bots / link-preview fetchers aren't
counted; a reload within DEDUPE of the same visitor isn't a new visit (nor a double tap a new click).
Admin: GET /api/admin/web (per day and source, totals); the promo analyst gets the days around a post
(promo_insights.job_json)."""
import hashlib
import re
import secrets
import time
import urllib.parse
from datetime import timedelta, timezone

from quart import g, jsonify, redirect, request
from sqlalchemy import select

from . import security
from .db import Config, WebEvent, utcnow
from .limits import SERVER_TZ

PLAY_URL = "https://play.google.com/store/apps/details?id=com.scriptum_zeta.momentum"
LINKS = {"ig": "instagram", "tt": "tiktok"}               # short path -> source
# ?src= / ?utm_source= values (Instagram adds utm_source=ig + fbclid to the bio link itself, owner's copy 2026-12-14)
ALIASES = {**LINKS, "instagram": "instagram", "insta": "instagram", "tiktok": "tiktok"}
SOURCES = ("instagram", "tiktok", "google", "other", "direct")
KINDS = ("visit", "play")
DEDUPE = {"visit": 30 * 60, "play": 60}                   # seconds
BOTS = re.compile(r"bot|crawl|spider|slurp|preview|facebookexternalhit|meta-external|bytespider|embedly|curl|wget|"
                  r"python|httpx|go-http|java/|okhttp|headless|lighthouse|pingdom|uptime|monitor|scan", re.I)
MAX_DAYS = 90


def source_of(src, referrer, agent, fbclid=False):
    """instagram | tiktok | google | other | direct - an explicit ?src / ?utm_source / short link first, then the in-app
    browser, then Meta's click id (we're only on Instagram, not Facebook), then the referrer's host."""
    src = (src or "").strip().lower()
    if src in ALIASES:
        return ALIASES[src]
    if src in SOURCES:
        return src
    if re.search(r"Instagram", agent or ""):
        return "instagram"
    if re.search(r"TikTok|musical_ly|BytedanceWebview|trill", agent or "", re.I):
        return "tiktok"
    if fbclid:
        return "instagram"
    host = ref_host(referrer)
    if not host:
        return "direct"
    if "instagram" in host:
        return "instagram"
    if "tiktok" in host:
        return "tiktok"
    if re.search(r"(^|\.)google\.", host):
        return "google"
    return "other"


def ref_host(referrer):
    try:
        host = (urllib.parse.urlsplit(referrer or "").hostname or "").lower()
    except ValueError:
        return ""
    return "" if host in ("momentum.mal-zeta.de", "localhost", "127.0.0.1") else host[:80]


async def _salt(s, day):
    """Today's salt (kept in the config table only for today, so restarts don't double the uniques)."""
    row = await s.get(Config, "web_salt")
    if row is not None and row.value.startswith(f"{day}|"):
        return row.value.split("|", 1)[1]
    salt = secrets.token_hex(16)
    if row is None:
        s.add(Config(key="web_salt", value=f"{day}|{salt}"))
    else:
        row.value = f"{day}|{salt}"
    return salt


def berlin_day(at):
    """The Berlin calendar day of a naive UTC time."""
    return at.replace(tzinfo=timezone.utc).astimezone(SERVER_TZ).date()


async def record(app, kind, source):
    """One visit / tap (not for bots, not twice in DEDUPE); answers whether it was stored."""
    agent = request.headers.get("User-Agent", "")
    if not agent or BOTS.search(agent) or request.method != "GET":
        return False
    now = utcnow()
    day = berlin_day(now)
    async with app.db.session() as s:
        salt = await _salt(s, day)
        visitor = hashlib.sha256(f"{salt}|{security.client_ip()}|{agent}".encode()).hexdigest()[:16]
        recent = app.web_recent
        key, t = (visitor, kind, source), time.monotonic()
        if t - recent.get(key, -1e9) < DEDUPE[kind]:
            await s.commit()
            return False
        recent[key] = t
        if len(recent) > 20000:                               # forget the old ones now and then
            for k in [k for k, v in recent.items() if t - v > max(DEDUPE.values())]:
                recent.pop(k, None)
        s.add(WebEvent(at=now, kind=kind, source=source, ref_host=ref_host(request.headers.get("Referer", "")),
                       visitor=visitor))
        await s.commit()
    return True


def query():
    """The page's query parameters - also when they arrive URL-encoded as a whole ("?utm_source%3Dig%26fbclid%3D..."),
    as a link copied out of Instagram's redirector (l.instagram.com/?u=...) can look."""
    args = {k: v for k, v in request.args.items()}
    raw = request.query_string.decode("latin-1")
    if not any(k in args for k in ("src", "utm_source", "fbclid")) and "%3d" in raw.lower():
        decoded = urllib.parse.parse_qs(urllib.parse.unquote(raw).lstrip("?"))
        args.update({k: v[0] for k, v in decoded.items() if v})
    return args


def play_url(source):
    return PLAY_URL + "&referrer=" + urllib.parse.quote(f"utm_source={source}&utm_medium=web&utm_campaign=landing")


async def summary(s, days, now=None):
    """{"days": [{day, visits, visitors, play, sources: {source: {visits, visitors, play}}}] newest first,
    "totals": {"today" | "d7" | "d30": {visits, visitors, play, sources}}, "referrers": [[host, visits]]}"""
    now = now or utcnow()
    today = berlin_day(now)
    start = today - timedelta(days=days - 1)
    rows = list(await s.scalars(select(WebEvent).where(WebEvent.at >= now - timedelta(days=days + 1))))

    def empty():
        return {"visits": 0, "visitors": set(), "play": 0, "players": set()}

    per_day = {}
    totals = {"today": {}, "d7": {}, "d30": {}}
    refs = {}
    for e in rows:
        day = berlin_day(e.at)
        if day < start:
            continue
        buckets = [per_day.setdefault(day, {}).setdefault(e.source, empty())]
        age = (today - day).days
        for name, span in (("today", 1), ("d7", 7), ("d30", 30)):
            if age < span:
                buckets.append(totals[name].setdefault(e.source, empty()))
        for b in buckets:
            if e.kind == "visit":
                b["visits"] += 1
                b["visitors"].add(e.visitor)
            else:
                b["play"] += 1
                b["players"].add(e.visitor)
        if e.kind == "visit" and e.ref_host:
            refs[e.ref_host] = refs.get(e.ref_host, 0) + 1

    def out(by_source):
        srcs = {k: {"visits": v["visits"], "visitors": len(v["visitors"]), "play": v["play"],
                    "play_visitors": len(v["players"])} for k, v in by_source.items()}
        total = {k: sum(x[k] for x in srcs.values()) for k in ("visits", "visitors", "play", "play_visitors")}
        total["rate"] = round(100 * total["play_visitors"] / total["visitors"], 1) if total["visitors"] else None
        return {**total, "sources": srcs}

    return {
        "days": [{"day": d.isoformat(), **out(per_day.get(d, {}))} for d in
                 (today - timedelta(days=i) for i in range(days))],
        "totals": {k: out(v) for k, v in totals.items()},
        "referrers": sorted(refs.items(), key=lambda kv: -kv[1])[:10],
    }


def register_public(app, landing):
    """`landing(source)` renders the welcome page with its Play button pointing at /go/play?src=<source>."""
    app.web_recent = {}

    async def visit(src):
        args = query()
        source = source_of(src or args.get("utm_source", ""), request.headers.get("Referer", ""),
                           request.headers.get("User-Agent", ""), bool(args.get("fbclid")))
        await record(app, "visit", source)
        return landing(source)

    @app.get("/")
    async def index():
        """The welcome page: Android from Google Play, iPhones the web app (counted, with where they came from)."""
        return await visit(query().get("src", ""))

    @app.get("/ig")
    async def from_instagram():
        return await visit("ig")

    @app.get("/tt")
    async def from_tiktok():
        return await visit("tt")

    @app.get("/go/play")
    async def go_play():
        src = request.args.get("src", "")
        source = src if src in SOURCES else source_of(src, request.headers.get("Referer", ""),
                                                      request.headers.get("User-Agent", ""))
        await record(app, "play", source)
        return redirect(play_url(source), 302)


def register_admin(app, admin_only):
    @app.get("/api/admin/web")
    @admin_only
    async def admin_web():
        """?days=1..90 (default 30): visits / unique visitors / Play taps per day and source, the totals, the bio links."""
        from .promo import public_url
        days = min(max(request.args.get("days", 30, type=int), 1), MAX_DAYS)
        base = public_url()
        return jsonify(**await summary(g.s, days), links={"instagram": f"{base}/ig", "tiktok": f"{base}/tt"})

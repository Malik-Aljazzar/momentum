"""Connecting the app's TikTok account (the page /tiktok, Login Kit; TikTok's reviewers see it in the demo video).

The page is static; it logs in as admin (`/api/admin/login`, password + code) and sends the admin token with every call.
"Connect" -> POST /api/admin/tiktok/start answers TikTok's authorize URL (state kept in Config `promo_tt_state`, 10 min,
single use) -> TikTok sends the browser back to `<origin>/tiktok?code=&state=` -> the page POSTs both to
/api/admin/tiktok/connect, which swaps the code for the tokens (`promo_tt_*`, the same ones `TikTok._access` refreshes)
and stores who is connected (`promo_tt_user`). The redirect URI must be registered in TikTok's developer portal.
"""
import json
import logging
import os
import secrets
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

from quart import Response, g, jsonify, request

from . import promo_channels
from .db import utcnow
from .promo import _config, _set_config
from .promo_channels import ChannelError, TT_API, _FORM, _form, _http

log = logging.getLogger(__name__)

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
# video.list + user.info.stats (the posts' numbers, server/promo_insights.py) only once they're added to the app at
# TikTok - asking for a scope the app doesn't have makes the login fail
SCOPES = os.environ.get("TIKTOK_SCOPES", "user.info.basic,video.publish").replace(" ", "")
STATE_MINUTES = 10


def register(app, db, admin_only, api_error):
    def channel():
        ch = app.promo_channels.get("tiktok")
        if not isinstance(ch, promo_channels.TikTok) or not (ch.key and ch.secret):
            raise api_error("TikTok ist nicht eingerichtet (TIKTOK_CLIENT_KEY / _SECRET)",
                            "TikTok isn't set up (TIKTOK_CLIENT_KEY / _SECRET)", 404)
        return ch

    def redirect_uri():
        base = os.environ.get("PUBLIC_URL", "").rstrip("/")
        if not base:
            base = f"{request.headers.get('X-Forwarded-Proto', request.scheme)}://{request.host}"
        return f"{base}/tiktok"

    @app.get("/tiktok")
    async def tiktok_page():
        page = (Path(__file__).parent / "tiktok.html").read_text(encoding="utf-8")
        return Response(page, content_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})

    @app.get("/api/admin/tiktok")
    @admin_only
    async def tiktok_status():
        """{configured, connected, user: {display_name, avatar_url} | null, scopes}"""
        ch = app.promo_channels.get("tiktok")
        configured = isinstance(ch, promo_channels.TikTok) and bool(ch.key and ch.secret)
        raw = await _config(g.s, "promo_tt_user")
        try:
            user = json.loads(raw) if raw else None
        except ValueError:
            user = None
        connected = configured and bool(await _config(g.s, "promo_tt_refresh") or (ch and ch.seed))
        return jsonify(configured=configured, connected=connected, user=user if connected else None, scopes=SCOPES.split(","))

    @app.post("/api/admin/tiktok/start")
    @admin_only
    async def tiktok_start():
        ch = channel()
        state = secrets.token_urlsafe(24)
        until = (utcnow() + timedelta(minutes=STATE_MINUTES)).isoformat()
        await _set_config(g.s, "promo_tt_state", f"{state}|{until}")
        url = AUTH_URL + "?" + urllib.parse.urlencode({
            "client_key": ch.key, "scope": SCOPES, "response_type": "code",
            "redirect_uri": redirect_uri(), "state": state})
        return jsonify(url=url)

    @app.post("/api/admin/tiktok/connect")
    @admin_only
    async def tiktok_connect():
        """{"code", "state"} from TikTok's redirect: the code becomes the tokens, the account is looked up."""
        ch = channel()
        data = await request.get_json(force=True, silent=True) or {}
        code, state = str(data.get("code") or ""), str(data.get("state") or "")
        saved = await _config(g.s, "promo_tt_state")
        await _set_config(g.s, "promo_tt_state", "")            # single use, whatever happens next
        expected, _, until = saved.partition("|")
        try:
            fresh = bool(expected) and datetime.fromisoformat(until) > utcnow()
        except ValueError:
            fresh = False
        if not (code and fresh and secrets.compare_digest(state, expected)):
            await g.s.commit()
            raise api_error("Die Anmeldung ist abgelaufen - bitte noch einmal verbinden",
                            "The sign-in expired - please connect again")
        try:
            _, tok = await _http("POST", f"{TT_API}/v2/oauth/token/", _form({
                "client_key": ch.key, "client_secret": ch.secret, "code": code, "grant_type": "authorization_code",
                "redirect_uri": redirect_uri()}), {**_FORM, "Cache-Control": "no-cache"})
            if not tok.get("access_token"):
                raise ChannelError(tok.get("error_description") or tok.get("error") or "no token")
            _, info = await _http("GET", f"{TT_API}/v2/user/info/?fields=open_id,display_name,avatar_url", None,
                                  {"Authorization": f"Bearer {tok['access_token']}"})
        except ChannelError as e:
            await g.s.commit()
            log.warning("tiktok connect failed: %s", e)
            raise api_error("TikTok hat die Verbindung abgelehnt", f"TikTok refused the connection: {e}"[:300], 502)
        who = ((info.get("data") or {}).get("user")) or {}
        s = g.s
        async with app.promo_lock:
            await _set_config(s, "promo_tt_access", tok["access_token"])
            await _set_config(s, "promo_tt_expires", (utcnow()
                              + timedelta(seconds=int(tok.get("expires_in") or 86400))).isoformat())
            await _set_config(s, "promo_tt_refresh", tok.get("refresh_token") or "")
            await _set_config(s, "promo_tt_scope", str(tok.get("scope") or "")[:200])
            await _set_config(s, "promo_tt_user", json.dumps({"display_name": who.get("display_name", ""),
                                                              "avatar_url": who.get("avatar_url", "")}))
            await s.commit()
        return jsonify(ok=True, user={"display_name": who.get("display_name", ""), "avatar_url": who.get("avatar_url", "")})

    @app.post("/api/admin/tiktok/disconnect")
    @admin_only
    async def tiktok_disconnect():
        s = g.s
        for key in ("promo_tt_access", "promo_tt_expires", "promo_tt_refresh", "promo_tt_user", "promo_tt_state",
                    "promo_tt_scope"):
            await _set_config(s, key, "")
        return jsonify(ok=True)


"""The platforms promo posts go to (server/promo.py): Instagram (API with Instagram Login) and TikTok (Content Posting API).

Config in the server's .env (any empty = that channel is off, its posts become "manual"): INSTAGRAM_USER_ID,
INSTAGRAM_TOKEN, TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET, TIKTOK_REFRESH_TOKEN, PUBLIC_URL (where Instagram fetches the
files: `/api/promo-public/...`). The tokens in .env are only the seed: both platforms rotate them, the refreshed ones
live in the config table (`promo_ig_*`, `promo_tt_*`) and win from then on; each refresh is committed at once.

A channel's `publish(ctx, post, rev, files)` gets the publishing context of promo.py (config, signed file URLs, the
post's saved progress) and returns {"id", "url"?}. It saves the platform's ids (`ctx.save`) right after they exist, so a
restart resumes instead of posting twice: Instagram checks the container's `status_code`, TikTok's `publish_id` is kept.
"""
import asyncio
import io
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

log = logging.getLogger(__name__)

IG_API = "https://graph.instagram.com/v22.0"
IG_REFRESH = "https://graph.instagram.com/refresh_access_token"
FB_API = "https://graph.facebook.com/v22.0"       # tokens of Facebook Login for Business (system user, "EAA..."): never expire
IG_REFRESH_EVERY = timedelta(days=7)   # a long-lived token (60 days) can be refreshed once it is 24 h old
TT_API = "https://open.tiktokapis.com"
POLL_SECONDS = 5
POLL_MAX_SECONDS = 600                 # a container / an upload that isn't done after this fails
HTTP_TIMEOUT = 30
UPLOAD_TIMEOUT = 300
MIN_RATIO, MAX_RATIO = 4 / 5, 1.91     # Instagram's feed: 4:5 .. 1.91:1
MAX_WIDTH = 1080
TT_CHUNK = 10 * 1024 * 1024            # 5..64 MB; the last chunk takes the rest (up to 128 MB); < 5 MB = one chunk
TT_MAX_CHUNKS = 1000


def tiktok_chunks(size):
    """(chunk_size, count) for TikTok's FILE_UPLOAD: one chunk of exactly `size` when it fits in one (TikTok rejects
    a chunk_size smaller than video_size for a single chunk - "The chunk size is invalid"), else TT_CHUNK each and
    the last chunk takes the rest."""
    count = max(1, size // TT_CHUNK)
    if count > TT_MAX_CHUNKS:
        raise ChannelError("the video is too big for TikTok")
    return (size, 1) if count == 1 else (TT_CHUNK, count)


class ChannelError(Exception):
    """A platform refused or didn't answer."""


# ---------------------------------------------------------------- http (tests patch `_http`)

def _request(method, url, data, headers, timeout):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        body = e.read()[:500].decode("utf-8", "replace")
        raise ChannelError(f"HTTP {e.code}: {body}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ChannelError(str(e)) from e


async def _http(method, url, data=None, headers=None, timeout=HTTP_TIMEOUT):
    """(status, parsed JSON or {}) - HTTP errors and network problems raise ChannelError."""
    status, body = await asyncio.to_thread(_request, method, url, data, headers, timeout)
    try:
        parsed = json.loads(body) if body else {}
    except ValueError:
        parsed = {}
    return status, parsed if isinstance(parsed, dict) else {}


def _form(params):
    return urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}).encode()


_FORM = {"Content-Type": "application/x-www-form-urlencoded"}


# ---------------------------------------------------------------- the channels' base

class Channel:
    """A platform the posts go to. `enabled` = connected (its config is there)."""
    name = ""
    enabled = False

    def supports(self, kind):
        return True

    async def publish(self, ctx, post, revision, files):
        raise NotImplementedError


# ---------------------------------------------------------------- pictures for Instagram

def instagram_jpeg(data):
    """A slide as the JPEG Instagram takes: 4:5 .. 1.91:1 (padded with black, nothing cut off), at most 1080 px wide."""
    from PIL import Image
    im = Image.open(io.BytesIO(data))
    if im.mode in ("RGBA", "LA", "P"):
        rgba = im.convert("RGBA")
        base = Image.new("RGB", rgba.size, (0, 0, 0))
        base.paste(rgba, mask=rgba.getchannel("A"))
        im = base
    else:
        im = im.convert("RGB")
    w, h = im.size
    ratio = w / h
    if ratio < MIN_RATIO:
        w2, h2 = round(h * MIN_RATIO), h
    elif ratio > MAX_RATIO:
        w2, h2 = w, round(w / MAX_RATIO)
    else:
        w2, h2 = w, h
    if (w2, h2) != (w, h):
        canvas = Image.new("RGB", (w2, h2), (0, 0, 0))
        canvas.paste(im, ((w2 - w) // 2, (h2 - h) // 2))
        im = canvas
    if im.width > MAX_WIDTH:
        im = im.resize((MAX_WIDTH, round(im.height * MAX_WIDTH / im.width)), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=90, optimize=True)
    return out.getvalue()


# ---------------------------------------------------------------- Instagram

class Instagram(Channel):
    name = "instagram"

    def __init__(self, user_id=None, token=None):
        import os
        self.user_id = user_id if user_id is not None else os.environ.get("INSTAGRAM_USER_ID", "")
        self.seed = token if token is not None else os.environ.get("INSTAGRAM_TOKEN", "")

    @property
    def enabled(self):
        return bool(self.user_id and self.seed)

    async def _token(self, ctx):
        """The current token (config wins over the .env seed); refreshed about weekly. A refresh that fails isn't fatal."""
        token = await ctx.config("promo_ig_token") or self.seed
        last = await ctx.config("promo_ig_refreshed")
        try:
            due = not last or datetime.fromisoformat(last) < ctx.now() - IG_REFRESH_EVERY
        except ValueError:
            due = True
        if due and not token.startswith("EAA"):          # a system user token doesn't expire
            try:
                async with ctx.lock:
                    token = await ctx.config("promo_ig_token") or self.seed
                    _, data = await _http("GET", IG_REFRESH + "?" + urllib.parse.urlencode(
                        {"grant_type": "ig_refresh_token", "access_token": token}))
                    if data.get("access_token"):
                        token = data["access_token"]
                        await ctx.set_config("promo_ig_token", token)
                        await ctx.set_config("promo_ig_refreshed", ctx.now().isoformat())
                        await ctx.commit()
            except Exception as e:                       # noqa: BLE001 - the old token usually still works
                log.warning("instagram token refresh failed: %s", e)
        return token

    @staticmethod
    def _api(token):
        return FB_API if token.startswith("EAA") else IG_API

    async def _get(self, path, token, **params):
        return (await _http("GET", f"{self._api(token)}/{path}?" + urllib.parse.urlencode({**params, "access_token": token})))[1]

    async def _post(self, path, token, **params):
        return (await _http("POST", f"{self._api(token)}/{path}", _form({**params, "access_token": token}), _FORM))[1]

    async def _status(self, container, token):
        data = await self._get(container, token, fields="status_code")
        return str(data.get("status_code") or "").upper()

    async def _wait(self, container, token):
        """Polls until the container is FINISHED (or already PUBLISHED); ERROR / EXPIRED / too long raise."""
        deadline = time.monotonic() + POLL_MAX_SECONDS
        while True:
            st = await self._status(container, token)
            if st in ("FINISHED", "PUBLISHED"):
                return st
            if st in ("ERROR", "EXPIRED"):
                raise ChannelError(f"instagram container {container}: {st}")
            if time.monotonic() > deadline:
                raise ChannelError(f"instagram container {container} still {st or 'unknown'} after {POLL_MAX_SECONDS} s")
            await asyncio.sleep(POLL_SECONDS)

    async def _build(self, ctx, rev, files, token):
        caption = ctx.caption(rev)
        if rev_kind(files) == "video":
            made = await self._post(f"{self.user_id}/media", token, media_type="REELS", video_url=ctx.url(rev, 0, "mp4"),
                                    caption=caption, share_to_feed="true")
            return _need_id(made)
        images = [i for i, m in enumerate(files) if m.get("kind", "image") == "image"]
        if len(images) < 2:
            raise ChannelError("an Instagram carousel needs at least 2 pictures")
        children = []
        for i in images[:10]:
            made = await self._post(f"{self.user_id}/media", token, image_url=ctx.url(rev, i, "jpg"),
                                    is_carousel_item="true")
            children.append(_need_id(made))
        for child in children:                          # all children FINISHED before the parent
            await self._wait(child, token)
        made = await self._post(f"{self.user_id}/media", token, media_type="CAROUSEL", children=",".join(children),
                                caption=caption)
        return _need_id(made)

    async def publish(self, ctx, post, rev, files):
        token = await self._token(ctx)
        state = ctx.state(self.name)
        creation = state.get("creation_id")
        if creation:                                    # a resume: what became of the container?
            st = await self._status(creation, token)
            if st == "PUBLISHED":
                return {"id": creation, "note": "found published on resume"}
            if st in ("ERROR", "EXPIRED"):
                creation = None
        if not creation:
            creation = await self._build(ctx, rev, files, token)
            await ctx.save(self.name, {"creation_id": creation})
        if await self._wait(creation, token) == "PUBLISHED":
            return {"id": creation, "note": "found published on resume"}
        made = await self._post(f"{self.user_id}/media_publish", token, creation_id=creation)
        media_id = _need_id(made)
        out = {"id": media_id}
        try:
            link = (await self._get(media_id, token, fields="permalink")).get("permalink")
            if link:
                out["url"] = link
        except ChannelError:
            pass
        return out


def rev_kind(files):
    return "video" if files and files[0].get("kind") == "video" else "image"


def _need_id(data):
    if not data.get("id"):
        raise ChannelError("instagram answered without an id")
    return str(data["id"])


# ---------------------------------------------------------------- TikTok

class TikTok(Channel):
    name = "tiktok"

    def __init__(self, client_key=None, client_secret=None, refresh_token=None):
        import os
        self.key = client_key if client_key is not None else os.environ.get("TIKTOK_CLIENT_KEY", "")
        self.secret = client_secret if client_secret is not None else os.environ.get("TIKTOK_CLIENT_SECRET", "")
        self.seed = refresh_token if refresh_token is not None else os.environ.get("TIKTOK_REFRESH_TOKEN", "")

    @property
    def enabled(self):
        return bool(self.key and self.secret)       # the token: .env seed or the page /tiktok (tiktok_connect.py)

    def supports(self, kind):
        return kind == "video"         # photo posts need the domain verified at TikTok first: those stay manual

    async def _access(self, ctx):
        """A valid access token (24 h). Refreshing rotates BOTH tokens: persisted before anything else happens."""
        async with ctx.lock:
            token = await ctx.config("promo_tt_access")
            until = await ctx.config("promo_tt_expires")
            try:
                fresh = bool(token) and datetime.fromisoformat(until) > ctx.now() + timedelta(minutes=10)
            except ValueError:
                fresh = False
            if fresh:
                return token
            refresh = await ctx.config("promo_tt_refresh") or self.seed
            if not refresh:
                raise ChannelError("tiktok isn't connected (open /tiktok and connect the account)")
            _, data = await _http("POST", f"{TT_API}/v2/oauth/token/", _form({
                "client_key": self.key, "client_secret": self.secret, "grant_type": "refresh_token",
                "refresh_token": refresh}), {**_FORM, "Cache-Control": "no-cache"})
            if not data.get("access_token"):
                raise ChannelError(f"tiktok token refresh: {data.get('error_description') or data.get('error') or 'no token'}")
            await ctx.set_config("promo_tt_access", data["access_token"])
            await ctx.set_config("promo_tt_expires", (ctx.now() + timedelta(seconds=int(data.get("expires_in") or 86400))).isoformat())
            if data.get("refresh_token"):
                await ctx.set_config("promo_tt_refresh", data["refresh_token"])
            await ctx.commit()
            return data["access_token"]

    async def _api(self, path, token, body):
        _, data = await _http("POST", f"{TT_API}{path}", json.dumps(body).encode(),
                              {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"})
        err = data.get("error") or {}
        if err.get("code") not in (None, "ok"):
            raise ChannelError(f"tiktok {path}: {err.get('code')}: {err.get('message', '')}"[:300])
        return data.get("data") or {}

    async def _status(self, publish_id, token):
        return await self._api("/v2/post/publish/status/fetch/", token, {"publish_id": publish_id})

    async def _wait(self, publish_id, token):
        deadline = time.monotonic() + POLL_MAX_SECONDS
        while True:
            data = await self._status(publish_id, token)
            st = str(data.get("status") or "")
            if st == "PUBLISH_COMPLETE":
                return data
            if st == "FAILED":
                raise ChannelError(f"tiktok publish failed: {data.get('fail_reason') or 'unknown'}")
            if time.monotonic() > deadline:
                raise ChannelError(f"tiktok still {st or 'unknown'} after {POLL_MAX_SECONDS} s")
            await asyncio.sleep(POLL_SECONDS)

    @staticmethod
    def _done(publish_id, data):
        ids = data.get("publicaly_available_post_id") or data.get("publicly_available_post_id") or []
        return {"id": str(ids[0]) if ids else publish_id, "publish_id": publish_id}

    async def _upload(self, ctx, blob_key, upload_url, size, chunk, count):
        data = await ctx.read(blob_key)
        if data is None or len(data) != size:
            raise ChannelError("the video file is gone")
        for n in range(count):
            start = n * chunk
            end = size - 1 if n == count - 1 else start + chunk - 1
            await _http("PUT", upload_url, data[start:end + 1], {
                "Content-Type": "video/mp4", "Content-Length": str(end - start + 1),
                "Content-Range": f"bytes {start}-{end}/{size}"}, UPLOAD_TIMEOUT)

    async def publish(self, ctx, post, rev, files):
        if not files or files[0].get("kind") != "video":
            raise ChannelError("tiktok photo posts are manual")
        token = await self._access(ctx)
        state = ctx.state(self.name)
        publish_id = state.get("publish_id")
        if publish_id and state.get("uploaded"):          # a resume after the whole file went up: only wait
            return self._done(publish_id, await self._wait(publish_id, token))
        if publish_id and ctx.resumed:                    # the file may have gone up completely: don't post twice
            raise ChannelError("interrupted while uploading to TikTok - check the account, then approve again")
        info = await self._api("/v2/post/publish/creator_info/query/", token, {})
        options = info.get("privacy_level_options") or []
        if not options:
            raise ChannelError("tiktok gave no privacy level for this account")
        # before TikTok's audit every post must be private; only TIKTOK_AUDITED=1 may go public
        public = os.environ.get("TIKTOK_AUDITED") == "1" and "PUBLIC_TO_EVERYONE" in options
        privacy = "PUBLIC_TO_EVERYONE" if public else ("SELF_ONLY" if "SELF_ONLY" in options else options[0])
        limit = info.get("max_video_post_duration_sec")
        if limit and files[0].get("duration") and float(files[0]["duration"]) > float(limit):
            raise ChannelError(f"the video is longer than this account may post ({limit} s)")
        key = files[0]["key"]
        size = await ctx.size(key)
        if size is None:
            raise ChannelError("the video file is gone")
        chunk, count = tiktok_chunks(size)
        init = await self._api("/v2/post/publish/video/init/", token, {
            "post_info": {"title": ctx.caption(rev)[:2200], "privacy_level": privacy, "disable_duet": False,
                          "disable_comment": False, "disable_stitch": False},
            "source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": count}})
        publish_id, upload_url = init.get("publish_id"), init.get("upload_url")
        if not publish_id or not upload_url:
            raise ChannelError("tiktok answered the init without publish_id / upload_url")
        await ctx.save(self.name, {"publish_id": publish_id})
        await self._upload(ctx, key, upload_url, size, chunk, count)
        await ctx.save(self.name, {"publish_id": publish_id, "uploaded": True})
        out = self._done(publish_id, await self._wait(publish_id, token))
        if privacy != "PUBLIC_TO_EVERYONE":
            out["note"] = f"posted as {privacy} (the app isn't audited yet)"
        return out


def default_channels():
    return {c.name: c for c in (Instagram(), TikTok())}

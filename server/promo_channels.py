"""The platforms promo posts go to (server/promo.py): Instagram (API with Instagram Login) and TikTok (Content Posting API).

Config in the server's .env (any empty = that channel is off, its posts become "manual"): INSTAGRAM_USER_ID,
INSTAGRAM_TOKEN, TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET, TIKTOK_REFRESH_TOKEN, PUBLIC_URL (where Instagram fetches the
files: `/api/promo-public/...`). The tokens in .env are only the seed: both platforms rotate them, the refreshed ones
live in the config table (`promo_ig_*`, `promo_tt_*`) and win from then on; each refresh is committed at once.

A channel's `publish(ctx, post, rev, files)` gets the publishing context of promo.py (config, signed file URLs, the
post's saved progress) and returns {"id", "url"?}. It saves the platform's ids (`ctx.save`) right after they exist, so a
restart resumes instead of posting twice: Instagram checks the container's `status_code`, TikTok's `publish_id` is kept.

`insights(ctx, post, entry)` answers a posted post's numbers ({"metrics", "comments"?, "account"?}, server/promo_insights.py)
or raises InsightsUnavailable when asking again soon won't help (a private post, no permission, no id); `read(ctx, method,
path, params, body)` is the analyst's read-only way to the platform's API (only reading paths, the server's token).
"""
import asyncio
import io
import json
import logging
import os
import re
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


class InsightsUnavailable(Exception):
    """No numbers for this post on this platform, and asking again right away won't change that: `status` "private"
    (only the account sees the post) or "unavailable" (no id, no permission, the channel is off)."""

    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status


IG_REEL_METRICS = ("views", "reach", "likes", "comments", "shares", "saved", "reposts", "total_interactions",
                   "ig_reels_avg_watch_time", "ig_reels_video_view_total_time", "reels_skip_rate")
IG_POST_METRICS = ("views", "reach", "likes", "comments", "shares", "saved", "reposts", "total_interactions",
                   "follows", "profile_visits", "profile_activity")
IG_READ_PATH = re.compile(r"[A-Za-z0-9_]{1,40}(/[a-z_]{1,30})?")
TT_FIELDS = "id,view_count,like_count,comment_count,share_count,duration,create_time"
TT_READS = {("GET", "/v2/user/info/"), ("POST", "/v2/video/list/"), ("POST", "/v2/video/query/")}
TT_NO_SCOPE = ("the TikTok login lacks the video.list permission - add video.list (and user.info.stats) to the app at "
               "TikTok, then connect again on /tiktok")


# ---------------------------------------------------------------- http (tests patch `_http`)

def _request(method, url, data, headers, timeout):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        body = e.read()[:4000].decode("utf-8", "replace")
        raise ChannelError(f"HTTP {e.code}: {platform_message(body)}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ChannelError(str(e)) from e


def platform_message(body):
    """A platform's own words from an error answer - Meta: error_user_title / error_user_msg / message with its code and
    subcode; TikTok: message / code - else the raw text. Report #80: the admin app showed "ChannelError: HTTP" and the
    reason (Meta's temporary block of 2026-12-11) stayed hidden in a cut-off JSON."""
    try:
        err = json.loads(body).get("error")
    except (ValueError, AttributeError):
        err = None
    if isinstance(err, dict):
        words = []
        for k in ("error_user_title", "error_user_msg", "message"):
            v = str(err.get(k) or "").strip()
            if v and v not in words:
                words.append(v)
        codes = ", ".join(f"{k} {err[k]}" for k in ("code", "error_subcode") if err.get(k) not in (None, "", "ok"))
        text = " - ".join(words)
        if text or codes:
            return (f"{text} ({codes})" if text and codes else text or codes)[:500]
    return body[:500]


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


def sound_link(audio_id):
    """Instagram's page of an audio (listen to it, see the Reels using it)."""
    return f"https://www.instagram.com/reels/audio/{audio_id}/"


# ---------------------------------------------------------------- the channels' base

class Channel:
    """A platform the posts go to. `enabled` = connected (its config is there)."""
    name = ""
    enabled = False

    def supports(self, kind):
        return True

    async def publish(self, ctx, post, revision, files):
        raise NotImplementedError

    async def insights(self, ctx, post, entry):
        raise InsightsUnavailable("unavailable", f"{self.name} gives no numbers")

    async def read(self, ctx, method, path, params, body):
        raise ChannelError(f"{self.name} has no API to read")


def _clean_params(params):
    """The analyst's query parameters: short strings only, never a token of its own."""
    if not isinstance(params, dict) or len(params) > 20:
        raise ChannelError("params: an object of at most 20 strings")
    out = {}
    for k, v in params.items():
        if not isinstance(k, str) or not re.fullmatch(r"[a-z_.]{1,40}", k) or k == "access_token":
            raise ChannelError(f"params: {k!r} isn't allowed")
        if not isinstance(v, (str, int, float)) or len(str(v)) > 500:
            raise ChannelError(f"params: {k!r} must be a short string")
        out[k] = str(v)
    return out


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
            sound = json.loads(rev.sound) if getattr(rev, "sound", "") else None
            if sound and files[0].get("plain"):         # the version without our music + Instagram's sound on top
                made = await self._post(
                    f"{self.user_id}/media", token, media_type="REELS", video_url=ctx.url(rev, 0, "mp4") + "?plain=1",
                    caption=caption, share_to_feed="true", audio_configuration=json.dumps(
                        {"audio_id": sound["audio_id"], "audio_volume": sound["audio_volume"],
                         "video_volume": sound["video_volume"]}))
            else:
                made = await self._post(f"{self.user_id}/media", token, media_type="REELS",
                                        video_url=ctx.url(rev, 0, "mp4"), caption=caption, share_to_feed="true")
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

    async def insights(self, ctx, post, entry):
        media_id = str(entry.get("id") or "")
        if not media_id:
            raise InsightsUnavailable("unavailable", "no Instagram id (posted by hand?)")
        token = await self._token(ctx)

        async def get(path, **params):
            return await self._get(path, token, **params)
        try:
            metrics = await _ig_metrics(get, media_id, IG_REEL_METRICS if post.kind == "video" else IG_POST_METRICS)
        except ChannelError as e:
            if re.search(r"does not exist|Unsupported get request", str(e)):
                raise InsightsUnavailable("unavailable", "the post is gone on Instagram") from e
            raise
        out = {"metrics": metrics}
        try:                                        # what people wrote; never at the cost of the numbers
            data = await get(f"{media_id}/comments", fields="text,timestamp,like_count", limit="50")
            out["comments"] = [{"text": str(c.get("text", ""))[:300], "likes": c.get("like_count") or 0,
                                "at": c.get("timestamp", "")} for c in (data.get("data") or [])[:50]]
        except ChannelError as e:
            log.info("instagram comments of %s: %s", media_id, e)
        try:
            account = await get(self.user_id, fields="followers_count,media_count")
            out["account"] = {k: account[k] for k in ("followers_count", "media_count") if k in account}
        except ChannelError as e:
            log.info("instagram account numbers: %s", e)
        return out

    async def sounds(self, ctx, kind, query=""):
        """Instagram's audio a Reel can get when published (Audio API): trending ones without a query. Our business
        account gets the licensed library's music (no chart hits - tried 2026-12-15) and other creators' original
        sounds."""
        token = await self._token(ctx)
        params = {"audio_type": kind, "user_id": self.user_id}
        if query:
            params["search_query"] = query[:100]
        data = await self._get("ig_audio", token, **params)
        out = []
        for a in data.get("audio") or data.get("data") or []:
            if not isinstance(a, dict) or not str(a.get("audio_id") or "").isdigit():
                continue
            out.append(dict(audio_id=str(a["audio_id"]), type=a.get("audio_type") or kind,
                            title=str(a.get("title") or "")[:120],
                            artist=str(a.get("display_artist") or a.get("ig_username") or "")[:120],
                            duration=round((a.get("duration_in_ms") or 0) / 1000, 1),
                            link=a.get("on_platform_audio_preview_link") or sound_link(a["audio_id"]),
                            preview=a.get("download_url") or ""))
        return out

    async def read(self, ctx, method, path, params, body):
        """GET only (the Graph API changes nothing on GET): <id> or <id>/<edge>, "me" = our account."""
        if method != "GET" or not isinstance(path, str) or not IG_READ_PATH.fullmatch(path):
            raise ChannelError("instagram: only GET <id> or GET <id>/<edge> (e.g. 1789.../insights, me/media)")
        head, _, edge = path.partition("/")
        if head == "me":
            path = self.user_id + (f"/{edge}" if edge else "")
        token = await self._token(ctx)
        return await self._get(path, token, **_clean_params(params or {}))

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


# ---------------------------------------------------------------- numbers

async def _ig_metrics(get, media_id, wanted):
    """The media's insights in one call; a metric Instagram refuses for this kind of media (#100 "does not support
    the X metric" / "metric[i] must be one of") is dropped and the rest asked again."""
    wanted = list(wanted)
    while wanted:
        try:
            data = await get(f"{media_id}/insights", metric=",".join(wanted))
        except ChannelError as e:
            text = str(e)
            named = re.search(r"does not support the (\w+) metric", text)
            index = re.search(r"metric\[(\d+)\]", text)
            if named and named.group(1) in wanted:
                wanted.remove(named.group(1))
            elif index and int(index.group(1)) < len(wanted):
                wanted.pop(int(index.group(1)))
            else:
                raise
            continue
        out = {}
        for item in data.get("data") or []:
            values = item.get("values") or []
            value = values[0].get("value") if values else (item.get("total_value") or {}).get("value")
            if isinstance(value, (int, float)) and item.get("name"):
                out[item["name"]] = value
        return out
    return {}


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
            if data.get("scope"):                        # what the account really granted (numbers need video.list)
                await ctx.set_config("promo_tt_scope", str(data["scope"])[:200])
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

    async def _granted(self, ctx, scope):
        """True / False when the login's scopes are known (stored at connecting / refreshing), None when not."""
        granted = await ctx.config("promo_tt_scope")
        return (scope in granted.replace(" ", ",").split(",")) if granted else None

    async def insights(self, ctx, post, entry):
        """view / like / comment / share counts (Display API, scope video.list). TikTok lists only public videos: a
        post sent as SELF_ONLY (before the audit) or without a public id is "private", not a bad post."""
        video_id = str(entry.get("id") or "")
        if not video_id:
            raise InsightsUnavailable("unavailable", "no TikTok id (posted by hand?)")
        if "SELF_ONLY" in str(entry.get("note") or ""):
            raise InsightsUnavailable("private", "posted as SELF_ONLY: only the account sees it until TikTok audits the app")
        if await self._granted(ctx, "video.list") is False:
            raise InsightsUnavailable("unavailable", TT_NO_SCOPE)
        token = await self._access(ctx)
        if not video_id.isdigit():                  # a publish_id: the public id comes once the post is public
            data = await self._status(entry.get("publish_id") or video_id, token)
            ids = data.get("publicaly_available_post_id") or data.get("publicly_available_post_id") or []
            if not ids:
                raise InsightsUnavailable("private", "TikTok names no public id for this post (it isn't public)")
            video_id = str(ids[0])
        try:
            data = await self._api(f"/v2/video/query/?fields={TT_FIELDS}", token, {"filters": {"video_ids": [video_id]}})
        except ChannelError as e:
            if "scope" in str(e).lower():
                raise InsightsUnavailable("unavailable", TT_NO_SCOPE) from e
            raise
        videos = data.get("videos") or []
        if not videos:
            raise InsightsUnavailable("private", "TikTok doesn't list this video (private or deleted)")
        v = videos[0]
        out = {"metrics": {k: v[k] for k in ("view_count", "like_count", "comment_count", "share_count", "duration")
                           if isinstance(v.get(k), (int, float))}}
        if await self._granted(ctx, "user.info.stats") is not False:
            try:
                _, info = await _http("GET", f"{TT_API}/v2/user/info/?fields=follower_count,likes_count,video_count",
                                      headers={"Authorization": f"Bearer {token}"})
                user = (info.get("data") or {}).get("user") or {}
                if user:
                    out["account"] = {k: user[k] for k in ("follower_count", "likes_count", "video_count") if k in user}
            except ChannelError as e:
                log.info("tiktok account numbers: %s", e)
        return out

    async def read(self, ctx, method, path, params, body):
        """Only TikTok's reading endpoints: GET /v2/user/info/, POST /v2/video/list/ and /v2/video/query/."""
        if (method, path) not in TT_READS:
            raise ChannelError("tiktok: only " + ", ".join(f"{m} {p}" for m, p in sorted(TT_READS)))
        if body is not None and (not isinstance(body, dict) or len(json.dumps(body)) > 4000):
            raise ChannelError("tiktok: body must be a small JSON object")
        token = await self._access(ctx)
        url = f"{TT_API}{path}"
        query = _clean_params(params or {})
        if query:
            url += "?" + urllib.parse.urlencode(query)
        headers = {"Authorization": f"Bearer {token}"}
        if method == "GET":
            return (await _http("GET", url, headers=headers))[1]
        return (await _http("POST", url, json.dumps(body or {}).encode(),
                            {**headers, "Content-Type": "application/json; charset=UTF-8"}))[1]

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

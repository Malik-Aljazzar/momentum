"""Content reports (Google Play's user-generated content policy): players report a post, comment, story, chat
message, profile or group of someone else; the admins look at it in the admin app ("Meldungen") and remove the
content or dismiss the report.

- Only what the reporter can see: posts / comments by `community.can_view_post`, stories by
  `stories.story_visible`, messages by chat membership, profiles unless their owner blocked the reporter,
  groups by `chat` visibility (member or public). Never the reporter's own content.
- One open report per reporter and target (a second one updates the reason / text), at most `MAX_PER_DAY` a day.
- A snapshot keeps the content as it was (text, a copy of the picture's small version under reports/content/,
  served only by the admin API): the report survives the author deleting it. Encrypted chats: the server can't
  read the message, so the reporter's app sends the opened text (and, for a photo, the opened picture as an upload)
  along - the reporter is told so in the sheet.
- No momentum bonus (that's for bug reports only: `service.report_bonus`), no GitHub issue (server/github.py
  syncs only `Report`).
- Handled reports are deleted with their files `KEEP_DAYS` after they were handled (`purge`, hourly).
"""
import json
import secrets
from datetime import timedelta

from quart import g, jsonify, request
from sqlalchemy import func, or_, select

from .blobs import BlobUnavailable
from .db import Block, Comment, ContentReport, Conversation, ConversationMember, Media, Message, Post, Story, User, utcnow
from .mentions import render_one

KINDS = ("post", "comment", "story", "message", "user", "group")
REASONS = ("spam", "harassment", "sexual", "hate", "other")
STATUSES = ("open", "removed", "ok", "done")
REMOVABLE = ("post", "comment", "story", "message")      # profiles / groups: "done" (dealt with by hand)
MAX_TEXT = 1000                  # the reporter's own words
MAX_PLAIN = 4000                 # an encrypted message's text, opened by the reporter's app
MAX_MEDIA = 10                   # pictures copied into a snapshot
MAX_PER_DAY = 30
KEEP_DAYS = 90
PREFIX = "reports/content/"


def iso(dt):
    return dt.isoformat() + "Z" if dt else None


class Target:
    """What is being reported: its owner, the snapshot's fields and the media to copy."""

    def __init__(self, owner_id, snapshot, media=(), keys=()):
        self.owner_id, self.snapshot, self.media, self.keys = owner_id, snapshot, list(media), list(keys)


async def find_target(s, me, kind, target_id, api_error):
    """The reported thing if the reporter may see it (404 otherwise)."""
    from .community import can_view_post
    from .social import is_blocked
    missing = api_error("Nicht gefunden", "Not found", 404)
    if kind == "post":
        post = await s.get(Post, target_id)
        if post is None or not await can_view_post(s, me.id, post):
            raise missing
        media = list(await s.scalars(select(Media).where(Media.post_id == post.id, Media.kind != "audio")
                                     .order_by(Media.position)))
        snap = dict(text=await render_one(s, post.text), post_kind=post.kind, location=post.location or "",
                    sound=post.sound_title or "")
        if post.kind == "rule" and post.rule_id:
            from .db import Rule
            rule = await s.get(Rule, post.rule_id)
            snap["rule"] = rule.name if rule else ""
        if post.kind == "milestone":
            snap["vehicle"] = post.vehicle or ""
        return Target(post.user_id, snap, media)
    if kind == "comment":
        c = await s.get(Comment, target_id)
        post = await s.get(Post, c.post_id) if c else None
        if post is None or not await can_view_post(s, me.id, post) or await is_blocked(s, me.id, c.user_id):
            raise missing
        return Target(c.user_id, dict(text=await render_one(s, c.text), post_id=post.id))
    if kind == "story":
        from .stories import story_visible
        st = await s.get(Story, target_id)
        if st is None or not await story_visible(s, me.id, st):
            raise missing
        md = await s.get(Media, st.media_id)
        return Target(st.user_id, dict(text="", sound=st.sound_title or ""), [md] if md else [])
    if kind == "message":
        mm = await s.get(Message, target_id)
        if mm is None or mm.kind is not None or await s.get(ConversationMember, (mm.conversation_id, me.id)) is None:
            raise missing
        conv = await s.get(Conversation, mm.conversation_id)
        md = await s.get(Media, mm.media_id) if mm.media_id else None
        snap = dict(text="" if mm.e2e else await render_one(s, mm.text), e2e=bool(mm.e2e),
                    chat=conv.name if conv.kind == "group" else "", chat_kind=conv.kind, conversation_id=conv.id,
                    media_kind=md.kind if md else None)
        if mm.share_kind:
            snap["share"] = f"{mm.share_kind} {mm.share_ref}"
        # an encrypted photo is ciphertext here: the reporter's app sends the opened one (see register)
        return Target(mm.user_id, snap, [md] if md and not md.encrypted else [])
    if kind == "user":
        user = await s.get(User, target_id)
        if user is None or await s.get(Block, (user.id, me.id)) is not None:     # they blocked me: gone for me
            raise missing
        return Target(user.id, dict(text=await render_one(s, user.bio), username=user.username),
                      keys=[user.avatar] if user.avatar and user.avatar.startswith("avatars/") else [])
    if kind == "group":
        conv = await s.get(Conversation, target_id)
        if conv is None or conv.kind != "group" or not (conv.public or await s.get(ConversationMember, (conv.id, me.id))):
            raise missing
        members = await s.scalar(select(func.count()).select_from(ConversationMember)
                                 .where(ConversationMember.conversation_id == conv.id)) or 0
        media = [md for md in [await s.get(Media, i) for i in (conv.avatar_media_id, conv.banner_media_id) if i] if md]
        return Target(None, dict(text="", group=conv.name, public=bool(conv.public), members=members), media)
    raise api_error("Art ungültig", "Invalid kind")


async def target_exists(s, kind, target_id):
    model = {"post": Post, "comment": Comment, "story": Story, "message": Message, "user": User,
             "group": Conversation}[kind]
    return await s.get(model, target_id) is not None


async def copy_files(blobs, media, keys):
    """Copies of the pictures (their small versions; a voice message as it is) under reports/content/<token>/:
    the snapshot keeps them when the original goes. Files that can't be read / stored now are left out."""
    base = PREFIX + secrets.token_hex(8)
    out = []
    sources = [(md.kind, md.thumb_key or md.key) for md in media[:MAX_MEDIA]] + [("image", k) for k in keys]
    for i, (kind, key) in enumerate(sources):
        try:
            obj = await blobs.get(key)
            if obj is None:
                continue
            name = key.rsplit("/", 1)[-1]
            ext = name.rsplit(".", 1)[-1] if "." in name else "bin"
            new = f"{base}/{i}.{ext}"
            await blobs.put(new, obj[0], obj[1])
        except BlobUnavailable:
            continue
        except Exception as e:                 # the storage limit: the report still goes through, without the copy
            from .storage import QuotaExceeded
            if not isinstance(e, QuotaExceeded):
                raise
            continue
        out.append(dict(kind="image" if kind == "video" else kind, key=new))     # a video: its still
    return out


async def delete_files(blobs, report):
    for key in filter(None, report.media_keys.split("\n")):
        if key.startswith(PREFIX):
            try:
                await blobs.delete(key)
            except BlobUnavailable:
                pass


async def purge(s, blobs, now=None):
    """Handled reports go KEEP_DAYS after they were handled, with their files. Returns how many."""
    cutoff = (now or utcnow()) - timedelta(days=KEEP_DAYS)
    old = list(await s.scalars(select(ContentReport).where(ContentReport.status != "open",
                                                           ContentReport.handled_at < cutoff).limit(500)))
    for r in old:
        await delete_files(blobs, r)
        await s.delete(r)
    await s.flush()
    return len(old)


async def forget_reporter(s, user_id):
    """Account deletion: the reports they filed stay (the content may still be a problem), without their account."""
    from sqlalchemy import update
    await s.execute(update(ContentReport).where(ContentReport.reporter_id == user_id).values(reporter_id=None))


async def remove_content(s, blobs, kind, target_id):
    """The admins' "remove": through the content's own deletion paths. False when it's already gone."""
    if kind == "post":
        if await s.get(Post, target_id) is None:
            return False
        from .posts import delete_posts
        await delete_posts(s, blobs, [target_id])
    elif kind == "comment":
        c = await s.get(Comment, target_id)
        if c is None:
            return False
        from .posts import delete_comments
        await delete_comments(s, c)
    elif kind == "story":
        if await s.get(Story, target_id) is None:
            return False
        from .stories import delete_stories
        await delete_stories(s, blobs, [target_id])
    elif kind == "message":
        if await s.get(Message, target_id) is None:
            return False
        from .chat import delete_messages
        await delete_messages(s, blobs, [target_id])
    return True


def report_json(r, exists=None, others=0):
    """For the admin app: the snapshot's files as admin blob paths."""
    snap = json.loads(r.snapshot or "{}")
    snap["media"] = [dict(kind=m.get("kind", "image"), url="/" + m["key"]) for m in snap.get("media", [])]
    return dict(id=r.id, kind=r.target_kind, target_id=r.target_id, reason=r.reason, text=r.text, status=r.status,
                reporter=r.reporter_name, owner=r.owner_name, snapshot=snap, platform=r.platform,
                created_at=iso(r.created_at), handled_at=iso(r.handled_at), handled_by=r.handled_by,
                exists=exists, others=others, removable=r.target_kind in REMOVABLE)


def register(app, authed, api_error, blobs):
    @app.post("/api/content-reports")
    @authed
    async def create_content_report():
        """{"kind": post|comment|story|message|user|group, "id": ..., "reason": spam|harassment|sexual|hate|other,
        "text": optional words, "platform": android|pwa}; encrypted messages also "plain_text" (the opened message)
        and "media_ids" (the opened photo, uploaded by the reporter). -> {ok, id, owner (username or null), blocked}"""
        from .posts import delete_media_blobs, report_platform
        s, me = g.s, g.user
        data = await request.get_json(force=True) or {}
        kind, reason = data.get("kind"), data.get("reason")
        if kind not in KINDS:
            raise api_error("Art ungültig", "Invalid kind")
        if reason not in REASONS:
            raise api_error("Grund ungültig", "Invalid reason")
        target_id = data.get("id")
        if kind == "user" and target_id is None and data.get("username"):
            target_id = await s.scalar(select(User.id).where(User.username == str(data["username"]).lower()))
        try:
            target_id = int(target_id)
        except (TypeError, ValueError):
            raise api_error("Nicht gefunden", "Not found", 404)
        target = await find_target(s, me, kind, target_id, api_error)
        if target.owner_id == me.id or (kind == "user" and target_id == me.id):
            raise api_error("Deine eigenen Inhalte kannst du nicht melden", "You can't report your own content")
        text = str(data.get("text") or "").strip()[:MAX_TEXT]
        owner = await s.get(User, target.owner_id) if target.owner_id else None
        reply = dict(ok=True, owner=owner.username if owner else None,
                     blocked=bool(owner and await s.get(Block, (me.id, owner.id))))
        open_one = await s.scalar(select(ContentReport).where(
            ContentReport.reporter_id == me.id, ContentReport.target_kind == kind, ContentReport.target_id == target_id,
            ContentReport.status == "open"))
        if open_one is not None:              # reported again while it waits: the newer reason / words count
            open_one.reason = reason
            if text:
                open_one.text = text
            return jsonify(**reply, id=open_one.id)
        recent = await s.scalar(select(func.count()).select_from(ContentReport).where(
            ContentReport.reporter_id == me.id, ContentReport.created_at > utcnow() - timedelta(days=1))) or 0
        if recent >= MAX_PER_DAY:
            raise api_error("Du hast heute schon sehr viel gemeldet – versuch es morgen wieder.",
                            "You've reported a lot today – please try again tomorrow.", 429)
        snap = target.snapshot
        files = await copy_files(blobs, target.media, target.keys)
        if kind == "message" and snap.get("e2e"):
            # the server can't read it: what the reporter's app opened (they were told it goes out unencrypted)
            snap["text"] = str(data.get("plain_text") or "").strip()[:MAX_PLAIN]
            snap["from_reporter"] = True
            ids = [int(i) for i in (data.get("media_ids") or [])][:1]
            uploads = list(await s.scalars(select(Media).where(Media.id.in_(ids), Media.user_id == me.id,
                                                               Media.attached.is_(False), Media.kind == "image"))) if ids else []
            # kept like every snapshot file (its small version under reports/content/), the upload itself goes
            files += await copy_files(blobs, uploads, [])
            await delete_media_blobs(blobs, uploads)
            for md in uploads:
                await s.delete(md)
        snap["media"] = files
        r = ContentReport(reporter_id=me.id, reporter_name=me.username, target_kind=kind, target_id=target_id,
                          owner_id=target.owner_id, owner_name=owner.username if owner else "", reason=reason,
                          text=text, snapshot=json.dumps(snap, ensure_ascii=False),
                          media_keys="\n".join(f["key"] for f in files), platform=report_platform(data))
        s.add(r)
        await s.flush()
        return jsonify(**reply, id=r.id)


def register_admin(app, admin_only, api_error):
    @app.get("/api/admin/content-reports")
    @admin_only
    async def admin_content_reports():
        """?status=open|removed|ok|done (default open), paged: open ones oldest first (a queue), handled ones the
        last handled first; counts per status."""
        from .posts import page_args
        s = g.s
        status = request.args.get("status", "open")
        if status not in STATUSES:
            raise api_error("Status ungültig", "Invalid status")
        offset, limit = page_args()
        order = (ContentReport.id,) if status == "open" else (ContentReport.handled_at.desc(), ContentReport.id.desc())
        rows = list(await s.scalars(select(ContentReport).where(ContentReport.status == status).order_by(*order)
                                    .offset(offset).limit(limit)))
        counts = dict((await s.execute(select(ContentReport.status, func.count()).group_by(ContentReport.status))).all())
        return jsonify(reports=[await one(r) for r in rows], counts={k: counts.get(k, 0) for k in STATUSES})

    async def one(r):
        others = await g.s.scalar(select(func.count()).select_from(ContentReport).where(
            ContentReport.target_kind == r.target_kind, ContentReport.target_id == r.target_id,
            ContentReport.status == "open", ContentReport.id != r.id)) or 0
        return report_json(r, await target_exists(g.s, r.target_kind, r.target_id), others)

    async def get_one(report_id):
        r = await g.s.get(ContentReport, report_id)
        if r is None:
            raise api_error("Nicht gefunden", "Not found", 404)
        return r

    @app.get("/api/admin/content-reports/<int:report_id>")
    @admin_only
    async def admin_content_report(report_id):
        return jsonify(report=await one(await get_one(report_id)))

    @app.put("/api/admin/content-reports/<int:report_id>")
    @admin_only
    async def admin_handle_content_report(report_id):
        """{"action": "remove" (posts / comments / stories / messages: deleted for everyone) | "ok" (nothing wrong)
        | "done" (dealt with - profiles / groups) | "open" (back to the queue)}. Every open report of the same
        content gets the same answer."""
        s = g.s
        r = await get_one(report_id)
        action = (await request.get_json(force=True) or {}).get("action")
        if action not in ("remove", "ok", "done", "open"):
            raise api_error("Aktion ungültig", "Invalid action")
        if action == "remove":
            if r.target_kind not in REMOVABLE:
                raise api_error("Profile und Gruppen lassen sich nicht entfernen – „Erledigt“ setzen",
                                "Profiles and groups can't be removed – mark them done")
            await remove_content(s, app.blobs, r.target_kind, r.target_id)
        status = {"remove": "removed"}.get(action, action)
        if status == "open":
            r.status, r.handled_at, r.handled_by = "open", None, ""
        else:
            same = list(await s.scalars(select(ContentReport).where(
                ContentReport.target_kind == r.target_kind, ContentReport.target_id == r.target_id,
                or_(ContentReport.status == "open", ContentReport.id == r.id))))
            for x in same:
                x.status, x.handled_at, x.handled_by = status, utcnow(), g.user.username
        await s.flush()
        return jsonify(report=await one(r))

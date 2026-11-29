"""Content reports (server/contentreports.py): players report what others posted, the admins remove it or let it be."""
import asyncio
import io
import os
from datetime import timedelta

from PIL import Image
from sqlalchemy import select

from .. import contentreports
from ..app import create_app
from ..blobs import MemoryStore
from ..db import ContentReport, Event, utcnow
from . import e2e_crypto as ec
from .test_admin import make_admin
from .test_community import friends
from .test_e2e import keyed, send
from .test_social import png, run, user


async def report(who, kind, target_id, reason="spam", status=200, **extra):
    return await who.req("post", "/api/content-reports", json={"kind": kind, "id": target_id, "reason": reason, **extra},
                         status=status)


def test_reports_need_visibility_and_go_once_per_target(tmp_path):
    async def scenario(app, c):
        ann, ben, cat = await user(c, "ann"), await user(c, "ben"), await user(c, "cat")
        await ben.req("post", "/api/users/ann/follow")
        md = (await ann.req("post", "/api/media", data=png(), ctype="image/png"))["media"]
        post = (await ann.req("post", "/api/posts", json={"text": "Hallo @ben", "media_ids": [md["id"]]}))["post"]

        await report(ben, "post", post["id"], reason="nope", status=400)
        await report(ben, "rule", post["id"], status=400)
        await report(ann, "post", post["id"], status=400)                     # not the own content
        r = await report(ben, "post", post["id"], text="Werbung")
        assert r["owner"] == "ann" and r["blocked"] is False
        # again while it waits: the same report, the newer reason counts
        again = await report(ben, "post", post["id"], reason="harassment")
        assert again["id"] == r["id"]
        async with app.db.session() as s:
            rows = list(await s.scalars(select(ContentReport)))
            assert len(rows) == 1 and rows[0].reason == "harassment" and rows[0].text == "Werbung"
            # no momentum for it (only bug reports give a bonus)
            assert not list(await s.scalars(select(Event).where(Event.kind == "report")))

        # only what one may see: a private account's post isn't there for strangers
        await ann.req("put", "/api/settings", json={"private": True})
        await report(cat, "post", post["id"], status=404)
        await report(cat, "post", 99999, status=404)
        await report(cat, "user", 99999, status=404)
        # a profile can still be reported (the header shows) - unless its owner blocked the reporter
        ann_id = (await cat.req("get", "/api/users/ann"))["profile"]["id"]
        assert (await report(cat, "user", ann_id, reason="hate"))["owner"] == "ann"
        await ann.req("post", "/api/users/ben/block")
        await report(ben, "user", ann_id, status=404)
        await report(cat, "user", (await cat.req("get", "/api/users/cat"))["profile"]["id"], status=400)    # oneself
    run(tmp_path, scenario)


def test_rate_limit(tmp_path):
    async def scenario(app, c):
        ann, ben = await user(c, "ann"), await user(c, "ben")
        post = (await ann.req("post", "/api/posts", json={"text": "hi"}))["post"]
        for i in range(contentreports.MAX_PER_DAY):
            comment = (await ann.req("post", f"/api/posts/{post['id']}/comments", json={"text": f"c{i}"}))["post"]["comment_list"][-1]
            await report(ben, "comment", comment["id"])
        await report(ben, "post", post["id"], status=429)
        async with app.db.session() as s:                     # a day later it works again
            for r in await s.scalars(select(ContentReport)):
                r.created_at -= timedelta(days=1, minutes=1)
            await s.commit()
        await report(ben, "post", post["id"])
    run(tmp_path, scenario)


def test_snapshot_survives_deletion_and_admins_remove_or_dismiss(tmp_path):
    async def scenario(app, c):
        ann, ben, boss = await user(c, "ann"), await user(c, "ben"), await user(c, "boss")
        await friends(ann, ben)
        md = (await ann.req("post", "/api/media", data=png(), ctype="image/png"))["media"]
        post = (await ann.req("post", "/api/posts", json={"text": "Mein Bild", "media_ids": [md["id"]]}))["post"]
        await ben.req("post", f"/api/posts/{post['id']}/comments", json={"text": "Gemein"})
        comment = (await ann.req("get", f"/api/posts/{post['id']}"))["post"]["comment_list"][0]
        story_md = (await ann.req("post", "/api/media", data=png(), ctype="image/png"))["media"]
        story = (await ann.req("post", "/api/stories", json={"media_id": story_md["id"]}))["story"]
        dm = (await ann.req("post", "/api/conversations/direct", json={"username": "ben"}))["conversation"]
        msg = (await ben.req("post", f"/api/conversations/{dm['id']}/messages", json={"text": "Du bist doof"}))["message"]

        await report(ben, "post", post["id"], reason="sexual")
        await report(ann, "comment", comment["id"], reason="harassment")
        await report(ben, "story", story["id"])
        await report(ann, "message", msg["id"], reason="harassment", text="Seit Tagen")
        await report(ben, "message", msg["id"], status=400)                    # own message
        await report(boss, "message", msg["id"], status=404)                   # not in the chat

        boss = await make_admin(app, c, boss)
        await ann.req("get", "/api/admin/content-reports", status=401)         # a game session
        res = await boss.req("get", "/api/admin/content-reports")
        assert res["counts"] == {"open": 4, "removed": 0, "ok": 0, "done": 0}
        by_kind = {r["kind"]: r for r in res["reports"]}
        assert [r["kind"] for r in res["reports"]] == ["post", "comment", "story", "message"]     # oldest first
        p = by_kind["post"]
        assert p["reporter"] == "ben" and p["owner"] == "ann" and p["reason"] == "sexual" and p["exists"]
        assert p["snapshot"]["text"] == "Mein Bild" and p["removable"]
        # the picture's copy is only for the admins
        url = p["snapshot"]["media"][0]["url"]
        assert url.startswith("/reports/content/")
        assert (await boss.req("get", "/api/admin/blob" + url))[:4] == b"RIFF"
        await ann.req("get", "/api/admin/blob" + url, status=401)
        await ann.req("get", url.replace("/reports/", "/media/"), status=404)
        m = by_kind["message"]
        assert m["snapshot"]["text"] == "Du bist doof" and m["text"] == "Seit Tagen" and not m["snapshot"]["e2e"]

        # the author deletes the post: the report keeps what it was
        await ann.req("delete", f"/api/posts/{post['id']}")
        p = (await boss.req("get", f"/api/admin/content-reports/{p['id']}"))["report"]
        assert not p["exists"] and p["snapshot"]["text"] == "Mein Bild"
        assert (await boss.req("get", "/api/admin/blob" + p["snapshot"]["media"][0]["url"]))[:4] == b"RIFF"
        await boss.req("put", f"/api/admin/content-reports/{p['id']}", json={"action": "remove"})   # gone already: fine

        # remove: the story and the message go for everyone
        await boss.req("put", f"/api/admin/content-reports/{by_kind['story']['id']}", json={"action": "remove"})
        await ben.req("get", f"/api/stories/{story['id']}", status=404)
        r = (await boss.req("put", f"/api/admin/content-reports/{m['id']}", json={"action": "remove"}))["report"]
        assert r["status"] == "removed" and r["handled_by"] == "boss" and not r["exists"]
        msgs = (await ann.req("get", f"/api/conversations/{dm['id']}/messages"))["messages"]
        assert "Du bist doof" not in [x["text"] for x in msgs]
        # dismissed: nothing is deleted
        r = (await boss.req("put", f"/api/admin/content-reports/{by_kind['comment']['id']}", json={"action": "ok"}))["report"]
        assert r["status"] == "ok" and r["snapshot"]["text"] == "Gemein"
        res = await boss.req("get", "/api/admin/content-reports?status=removed")
        assert res["counts"] == {"open": 0, "removed": 3, "ok": 1, "done": 0}
        await boss.req("get", "/api/admin/content-reports?status=new", status=400)
        await boss.req("put", f"/api/admin/content-reports/{m['id']}", json={"action": "delete"}, status=400)

        # after KEEP_DAYS the handled reports go, with their files
        files = [k for k in app.blobs.inner.objects if k.startswith("reports/content/")]
        assert files
        async with app.db.session() as s:
            assert await contentreports.purge(s, app.blobs, utcnow() + timedelta(days=contentreports.KEEP_DAYS + 1)) == 4
            await s.commit()
        assert not [k for k in app.blobs.inner.objects if k.startswith("reports/content/")]
    run(tmp_path, scenario)


def test_profiles_and_groups_are_marked_done_and_every_report_of_it_too(tmp_path):
    async def scenario(app, c):
        ann, ben, cat, boss = await user(c, "ann"), await user(c, "ben"), await user(c, "cat"), await user(c, "boss")
        await friends(ann, ben)
        await ann.req("put", "/api/settings", json={"bio": "Ich bin @ben"})
        group = (await ann.req("post", "/api/conversations/group", json={"name": "Laufgruppe", "usernames": ["ben"]}))["conversation"]
        await report(cat, "group", group["id"], status=404)                    # a private group, not a member
        await ann.req("put", f"/api/conversations/{group['id']}", json={"public": True})
        await report(cat, "group", group["id"], reason="hate")
        await report(ben, "group", group["id"])
        ann_id = (await ben.req("get", "/api/users/ann"))["profile"]["id"]
        await report(ben, "user", ann_id, reason="other", text="Fake")

        boss = await make_admin(app, c, boss)
        reports = (await boss.req("get", "/api/admin/content-reports"))["reports"]
        g1, g2, prof = reports
        assert g1["snapshot"]["group"] == "Laufgruppe" and g1["owner"] == "" and g1["others"] == 1 and not g1["removable"]
        assert prof["snapshot"]["text"] == "Ich bin @ben" and prof["snapshot"]["username"] == "ann"
        await boss.req("put", f"/api/admin/content-reports/{g1['id']}", json={"action": "remove"}, status=400)
        await boss.req("put", f"/api/admin/content-reports/{g1['id']}", json={"action": "done"})
        res = await boss.req("get", "/api/admin/content-reports?status=done")
        assert res["counts"]["done"] == 2 and res["counts"]["open"] == 1       # both reports of the group
        # back to the queue
        r = (await boss.req("put", f"/api/admin/content-reports/{g1['id']}", json={"action": "open"}))["report"]
        assert r["status"] == "open" and r["handled_at"] is None
        # the reporter deletes their account: the report stays, without the account
        await ben.req("delete", "/api/account")
        async with app.db.session() as s:
            rows = list(await s.scalars(select(ContentReport).where(ContentReport.reporter_name == "ben")))
            assert rows and all(r.reporter_id is None for r in rows)
    run(tmp_path, scenario)


def test_encrypted_messages_come_with_what_the_reporter_opened(tmp_path):
    async def scenario(app, c):
        ann, ben, boss = await keyed(c, "ann"), await keyed(c, "ben"), await user(c, "boss")
        await friends(ann, ben)
        dm = (await ann.req("post", "/api/conversations/direct", json={"username": "ben"}))["conversation"]
        assert dm["e2e"]
        sent = (await send(ann, dm["id"], "Geheime Beleidigung"))["message"]
        # a photo: ciphertext on the server, the reporter's app uploads the opened picture
        mkey = os.urandom(32)
        enc = (await ann.req("post", "/api/media/encrypted?kind=image&width=10&height=10",
                             data=ec.seal(mkey, b"x", None), ctype="application/octet-stream"))["media"]
        photo = (await send(ann, dm["id"], "", media_id=enc["id"], kind="image",
                            media={"k": ec.b64(mkey), "mime": "image/png"}))["message"]

        await report(ben, "message", sent["id"], reason="harassment", plain_text="Geheime Beleidigung")
        buf = io.BytesIO()
        Image.new("RGB", (300, 200), (200, 10, 10)).save(buf, "PNG")
        opened = (await ben.req("post", "/api/media", data=buf.getvalue(), ctype="image/png"))["media"]
        await report(ben, "message", photo["id"], reason="sexual", media_ids=[opened["id"]])
        await ben.req("get", opened["url"], status=404)        # the upload went into the report, not public

        boss = await make_admin(app, c, boss)
        text, pic = (await boss.req("get", "/api/admin/content-reports"))["reports"]
        assert text["snapshot"]["e2e"] and text["snapshot"]["from_reporter"] and text["snapshot"]["text"] == "Geheime Beleidigung"
        assert pic["snapshot"]["media_kind"] == "image" and len(pic["snapshot"]["media"]) == 1
        assert (await boss.req("get", "/api/admin/blob" + pic["snapshot"]["media"][0]["url"]))[:4] == b"RIFF"
    async def go():
        app = create_app(f"sqlite+aiosqlite:///{(tmp_path / 't.db').as_posix()}", blobs=MemoryStore(), e2e_default=True)
        async with app.test_app() as ta:
            await scenario(app, ta.test_client())
    asyncio.run(go())


def test_plain_messages_ignore_a_text_from_the_reporter(tmp_path):
    async def scenario(app, c):
        ann, ben, boss = await user(c, "ann"), await user(c, "ben"), await user(c, "boss")
        await friends(ann, ben)
        dm = (await ann.req("post", "/api/conversations/direct", json={"username": "ben"}))["conversation"]
        msg = (await ann.req("post", f"/api/conversations/{dm['id']}/messages", json={"text": "Hallo"}))["message"]
        await report(ben, "message", msg["id"], plain_text="Etwas ganz anderes")
        boss = await make_admin(app, c, boss)
        r = (await boss.req("get", "/api/admin/content-reports"))["reports"][0]
        assert r["snapshot"]["text"] == "Hallo" and not r["snapshot"].get("from_reporter")
    run(tmp_path, scenario)


def test_removing_a_comment_takes_its_thread(tmp_path):
    async def scenario(app, c):
        ann, ben, boss = await user(c, "ann"), await user(c, "ben"), await user(c, "boss")
        post = (await ann.req("post", "/api/posts", json={"text": "hi"}))["post"]
        top = (await ben.req("post", f"/api/posts/{post['id']}/comments", json={"text": "Spam!"}))["post"]["comment_list"][0]
        await ann.req("post", f"/api/posts/{post['id']}/comments", json={"text": "Lass das", "parent_id": top["id"]})
        await report(ann, "comment", top["id"])
        boss = await make_admin(app, c, boss)
        rid = (await boss.req("get", "/api/admin/content-reports"))["reports"][0]["id"]
        await boss.req("put", f"/api/admin/content-reports/{rid}", json={"action": "remove"})
        assert (await ann.req("get", f"/api/posts/{post['id']}"))["post"]["comment_list"] == []
    run(tmp_path, scenario)

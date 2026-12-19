"""Extensions (server/extensions.py): the catalog, downloading / switching on and off, their tabs in the state, data in
their own format (checked against the manifest's schema), limits, permissions, and that nobody reaches another
player's data, covers. The shipped one: the to-do list (one-off and recurring tasks that tap rules)."""
import json

import pytest
from sqlalchemy import func, select

from .. import extensions as ext
from .. import tablayout
from ..db import Settings, User
from .test_social import run as run_app, user


def run(tmp_path, scenario):
    """Extensions are off for players since 2026-11-29; these tests keep the system working for when they're back."""
    run_app(tmp_path, scenario, extensions_on=True)

TASK = {"name": "Beten", "repeat": {"type": "days", "every": 1}, "times": 5, "taps": [{"rule": 1, "n": 1}]}
BASE = "/api/extensions/todo/data/tasks"


def test_catalog_download_and_tab_in_the_state(tmp_path):
    async def scenario(app, c):
        ann = await user(c, "ann")
        cat = (await ann.req("get", "/api/extensions"))
        todo = next(e for e in cat["extensions"] if e["id"] == "todo")
        assert todo["official"] and not todo["installed"] and not todo["enabled"]
        assert todo["name"] == {"de": "To-do", "en": "To-do"} and todo["permissions"] == ["rules", "momentum"]
        assert todo["settings"] is True and todo["tile"].startswith("/api/extensions/todo/tile.png?v=")
        tile = await c.get(todo["tile"])
        assert tile.status_code == 200 and (await tile.get_data()).startswith(b"\x89PNG")
        assert [t["key"] for t in todo["tabs"]] == ["list", "done"]
        # Android apps from before tab layouts show `tab`: the first tab's name, the extension's own icon
        assert todo["tab"] == {"title": {"de": "To-do", "en": "To-do"}, "icon": "check"}
        assert all(e["id"] not in ("journal", "daylist") for e in cat["extensions"])          # retired
        # its card's picture: public (an <img> sends no token), cached for good (the address changes with it)
        assert todo["cover"].startswith("/api/extensions/todo/cover.png?v=")
        got = await c.get(todo["cover"])
        assert got.status_code == 200 and got.headers["content-type"] == "image/png"
        assert (await got.get_data()).startswith(b"\x89PNG") and "immutable" in got.headers["cache-control"]
        assert (await c.get("/api/extensions/nope/cover.png")).status_code == 404
        assert (await ann.req("get", "/api/state"))["state"]["extensions"] == []

        got = await ann.req("post", "/api/extensions/todo/install")
        assert got["extension"]["installed"] and got["extension"]["enabled"]
        page = got["page"]
        # the bridge and the look in front, offline by CSP, addresses lead to the server (filled in by the app)
        assert page.startswith("<!doctype html>") and page.lower().count("<!doctype") == 1
        assert "Content-Security-Policy" in page and "default-src 'none'" in page and "connect-src" not in page
        assert '<base href="__ORIGIN__/">' in page and "window.__momentumReceive" in page and "--yellow" in page
        assert page.index("Content-Security-Policy") < page.index("<script>") < page.index("momentum.rules.tap(")
        st = (await ann.req("get", "/api/state"))["state"]
        assert st["extensions"] == [dict(id="todo", version=todo["version"], name=todo["name"], icon="check",
                                         tabs=todo["tabs"], tab=todo["tab"], permissions=["rules", "momentum"], settings=True,
                                         enabled=True)]
        assert st["settings"]["tabs"] is None              # its tabs wait in the choice (settings -> tabs)
        # downloaded again (a new phone): the same page
        assert (await ann.req("get", "/api/extensions/todo/page"))["page"] == page

        # switched off: no tab; on again
        off = await ann.req("put", "/api/extensions/todo", json={"enabled": False})
        assert off["extensions"][0]["enabled"] is False and off["extension"]["installed"]
        assert (await ann.req("get", "/api/state"))["state"]["extensions"][0]["enabled"] is False
        await ann.req("put", "/api/extensions/todo", json={"enabled": "ja"}, status=400)
        await ann.req("put", "/api/extensions/todo", json={"enabled": True})
        await ann.req("get", "/api/extensions/nope/page", status=404)
    run(tmp_path, scenario)


def test_data_in_the_extensions_own_format(tmp_path):
    async def scenario(app, c):
        ann, ben = await user(c, "ann"), await user(c, "ben")
        # not downloaded: no data
        await ann.req("put", f"{BASE}/task001", json={"value": TASK}, status=409)
        await ann.req("post", "/api/extensions/todo/install")
        doc = (await ann.req("put", f"{BASE}/task003", json={"value": TASK}))["doc"]
        assert doc["key"] == "task003" and doc["value"] == TASK and doc["updated_at"]
        await ann.req("put", f"{BASE}/task002", json={"value": {"name": "Joggen", "repeat": {"type": "weekdays", "days": [1, 3, 5]}}})
        # a task's own icon (picked like a rule's: a sprite name or an emoji)
        for icon in ("star", "🙏"):
            await ann.req("put", f"{BASE}/task004", json={"value": {**TASK, "icon": icon}})
        await ann.req("put", f"{BASE}/task004", json={"value": {**TASK, "icon": ""}}, status=422)
        await ann.req("delete", f"{BASE}/task004")
        await ann.req("put", f"{BASE}/task001", json={"value": {"name": "Einkaufen", "repeat": {"type": "once", "date": "2026-11-18"}, "done": None}})
        assert (await ann.req("get", f"{BASE}/task003"))["doc"]["value"] == TASK
        await ann.req("get", f"{BASE}/nothere1", status=404)
        page = await ann.req("get", f"{BASE}?order=-key&limit=2")
        assert [d["key"] for d in page["docs"]] == ["task003", "task002"] and page["total"] == 3
        page = await ann.req("get", f"{BASE}?order=-key&limit=2&offset=2")
        assert [d["key"] for d in page["docs"]] == ["task001"]
        assert [d["key"] for d in (await ann.req("get", BASE))["docs"]][0] == "task001"
        # overwritten, not doubled
        await ann.req("put", f"{BASE}/task003", json={"value": {**TASK, "times": 3}})
        assert (await ann.req("get", BASE))["total"] == 3
        # a day's record
        day = {"t": {"task003": {"n": 5, "done": "2026-11-18T08:00:00Z", "ev": [12, 13], "gain": 40, "name": "Beten"}}}
        await ann.req("put", "/api/extensions/todo/data/days/2026-11-18", json={"value": day})
        await ann.req("put", "/api/extensions/todo/data/days/2026-11-18", json={"value": {"t": {"x": {"n": 100}}}}, status=422)

        # the manifest's format: key pattern, schema
        r = await ann.req("put", f"{BASE}/Heute!", json={"value": TASK}, status=422)
        assert "key" in r["error"].lower()
        for bad, where in (({"repeat": {"type": "days"}}, "name"), ({"name": "x", "repeat": {"type": "yearly"}}, "type"),
                           ({"name": 5, "repeat": {"type": "week"}}, "name"), ({**TASK, "color": "red"}, "color"),
                           ("nur Text", "value"), ({**TASK, "name": "x" * 81}, "name"), ({**TASK, "times": 0}, "times"),
                           ({**TASK, "taps": [{"rule": 1, "n": 21}]}, "n"), ({"name": "x", "repeat": {"type": "weekdays", "days": [8]}}, "days")):
            r = await ann.req("put", f"{BASE}/task009", json={"value": bad}, status=422)
            assert where in r["error"], (bad, r)
        await ann.req("put", f"{BASE}/task009", json={}, status=400)
        await ann.req("get", "/api/extensions/todo/data/other", status=404)

        # someone else: nothing of ann's
        await ben.req("get", BASE, status=409)
        await ben.req("post", "/api/extensions/todo/install")
        assert (await ben.req("get", BASE))["total"] == 0
        await ben.req("get", f"{BASE}/task003", status=404)

        # one deleted; the extension removed: all its data with it
        await ann.req("delete", f"{BASE}/task001")
        assert (await ann.req("get", BASE))["total"] == 2
        assert (await ann.req("delete", "/api/extensions/todo"))["extensions"] == []
        await ann.req("post", "/api/extensions/todo/install")
        assert (await ann.req("get", BASE))["total"] == 0
    run(tmp_path, scenario)


def test_limits_size_count_storage(tmp_path, monkeypatch):
    async def scenario(app, c):
        ann = await user(c, "ann")
        await ann.req("post", "/api/extensions/todo/install")
        task = {"name": "x" * 40, "repeat": {"type": "week"}}
        size = len(json.dumps(task, separators=(",", ":")))

        monkeypatch.setattr(ext, "DOC_BYTES", 40)
        await ann.req("put", f"{BASE}/task001", json={"value": task}, status=413)
        monkeypatch.setattr(ext, "DOC_BYTES", 16 * 1024)
        monkeypatch.setattr(ext, "TOTAL_BYTES", size * 2 + 10)
        await ann.req("put", f"{BASE}/task001", json={"value": task})
        await ann.req("put", f"{BASE}/task002", json={"value": task})
        await ann.req("put", f"{BASE}/task003", json={"value": task}, status=507)
        # rewriting one in place still fits
        await ann.req("put", f"{BASE}/task002", json={"value": {**task, "name": "y" * 40}})
    run(tmp_path, scenario)


def test_max_docs_and_account_deletion(tmp_path, monkeypatch):
    real = ext.check_manifest

    def two_docs(m, page):
        out = real(m, page)
        out["collections"]["tasks"]["max_docs"] = 2
        return out
    monkeypatch.setattr(ext, "check_manifest", two_docs)

    async def scenario(app, c):
        ann = await user(c, "ann")
        await ann.req("post", "/api/extensions/todo/install")
        for d in ("01", "02"):
            await ann.req("put", f"{BASE}/task0{d}", json={"value": {"name": d, "repeat": {"type": "week"}}})
        r = await ann.req("put", f"{BASE}/task003", json={"value": {"name": "3", "repeat": {"type": "week"}}}, status=507)
        assert "2" in r["error"]
        await ann.req("delete", "/api/account")
        async with app.db.session() as s:
            assert await s.scalar(select(func.count()).select_from(ext.ExtensionDoc)) == 0
            assert await s.scalar(select(func.count()).select_from(ext.UserExtension)) == 0
    run(tmp_path, scenario)


def test_every_shipped_extension_is_valid():
    shipped = ext.shipped()
    assert {m["id"] for m, *_ in shipped} >= {"todo"}
    for m, page, cover, tile in shipped:
        for pic in (cover, tile):
            assert pic is None or (pic.startswith(b"\x89PNG") and len(pic) <= ext.COVER_BYTES)
        assert all(set(t["name"]) == {"de", "en"} and t["icon"].startswith("tab_") for t in m["tabs"])
        assert len(page.encode()) <= ext.PAGE_BYTES


def test_manifest_and_schema_checks():
    good = dict(id="habit_notes", version="1.2.3", api=1, name={"de": "Notizen", "en": "Notes"},
                description={"de": "Kurz.", "en": "Short."}, icon="note",
                collections={"notes": {"schema": {"type": "object", "properties": {"t": {"type": "string", "maxLength": 10}}}}})
    m = ext.check_manifest(good, "<p>hi</p>")
    assert m["tabs"] == [] and m["collections"]["notes"]["max_docs"] == ext.MAX_DOCS and ext.legacy_tab(m) is None
    tab = {"key": "list", "name": {"de": "Liste", "en": "List"}, "icon": "tab_list"}
    two = ext.check_manifest({**good, "tabs": [tab, {**tab, "key": "stats", "icon": "tab_chart"}]}, "x")
    assert [t["key"] for t in two["tabs"]] == ["list", "stats"] and ext.legacy_tab(two) == {"title": tab["name"], "icon": "note"}
    assert ext.check_manifest({**good, "permissions": ["rules"]}, "x")["permissions"] == ["rules"]
    assert ext.check_manifest({**good, "permissions": ["momentum"]}, "x")["permissions"] == ["momentum"]
    # its square tile for the catalog's grid, its settings screen (the page with tab "settings": no tab may be called that)
    both = ext.check_manifest({**good, "tile": "tile.png", "settings": True}, "x")
    assert both["tile"] == "tile.png" and both["settings"] is True and "settings" not in m
    for bad in ({**good, "settings": "yes"}, {**good, "tile": "../tile.png"}, {**good, "tabs": [{**tab, "key": "settings"}]}):
        with pytest.raises(ext.Invalid):
            ext.check_manifest(bad, "x")
    for bad in ({**good, "permissions": ["network"]}, {**good, "permissions": ["rules", "rules"]}, {**good, "permissions": "rules"}):
        with pytest.raises(ext.Invalid):
            ext.check_manifest(bad, "x")
    for bad in ({**good, "tab": {"title": {"de": "N", "en": "N"}}},                 # API 1's single tab is gone
                {**good, "tabs": [tab, tab]}, {**good, "tabs": [{**tab, "key": "Bad"}]},
                {**good, "tabs": [{**tab, "icon": "note"}]}, {**good, "tabs": [{**tab, "name": {"de": "x"}}]},
                {**good, "tabs": [{**tab, "key": f"t{i}"} for i in range(ext.MAX_EXT_TABS + 1)]}, {**good, "tabs": tab}):
        with pytest.raises(ext.Invalid):
            ext.check_manifest(bad, "x")
    for bad in ({**good, "id": "Bad Id"}, {**good, "version": "1"}, {**good, "api": 2}, {**good, "name": {"de": "x"}},
                {**good, "icon": "no icon!"}, {**good, "collections": {"x": {"schema": {"type": "thing"}}}},
                {**good, "collections": {"x": {"schema": {"$ref": "#"}}}},
                {**good, "collections": {"x": {"schema": {}, "max_docs": 0}}},
                {**good, "collections": {"x": {"schema": {"pattern": "("}}}}):
        with pytest.raises(ext.Invalid):
            ext.check_manifest(bad, "<p>hi</p>")
    with pytest.raises(ext.Invalid):
        ext.check_manifest(good, "")
    with pytest.raises(ext.Invalid):
        ext.check_manifest(good, "x" * (ext.PAGE_BYTES + 1))
    # a cover: a PNG next to the manifest, small enough
    assert ext.check_manifest({**good, "cover": "cover.png"}, "x")["cover"] == "cover.png"
    assert "cover" not in m
    for bad in ("../cover.png", "cover.jpg", "", 5):
        with pytest.raises(ext.Invalid):
            ext.check_manifest({**good, "cover": bad}, "x")
    assert ext.check_cover(b"\x89PNG\r\n\x1a\nrest") == b"\x89PNG\r\n\x1a\nrest"
    for bad in (b"GIF89a", b"\x89PNG\r\n\x1a\n" + b"x" * ext.COVER_BYTES, "text"):
        with pytest.raises(ext.Invalid):
            ext.check_cover(bad)

    schema = {"type": "object", "required": ["n"], "properties": {
        "n": {"type": "integer", "minimum": 0, "maximum": 10},
        "tags": {"type": "array", "maxItems": 2, "items": {"type": "string", "enum": ["a", "b"]}},
        "v": {"type": ["number", "null"]}, "code": {"type": "string", "pattern": "^[A-Z]{3}$"}}}
    ext.validate({"n": 3, "tags": ["a", "b"], "v": None, "code": "ABC", "extra": True}, schema)
    ext.validate({"n": 3.0, "v": 2.5}, schema)                     # 3.0 is an integer in JSON
    for bad in ({}, {"n": 11}, {"n": 1.5}, {"n": True}, {"n": 1, "tags": ["a", "b", "a"]}, {"n": 1, "tags": ["c"]},
                {"n": 1, "v": "x"}, {"n": 1, "code": "abc"}, [1]):
        with pytest.raises(ext.Invalid):
            ext.validate(bad, schema)


def test_a_shipped_extension_that_is_gone_leaves_the_catalog(tmp_path, monkeypatch):
    real = ext.shipped

    async def scenario(app, c):
        ann = await user(c, "ann")
        await ann.req("post", "/api/extensions/todo/install")
        monkeypatch.setattr(ext, "shipped", lambda: [])
        async with app.db.session() as s:
            await ext.sync_shipped(s)
            await s.commit()
        assert [e["id"] for e in (await ann.req("get", "/api/extensions"))["extensions"]] == []
        assert (await ann.req("get", "/api/state"))["state"]["extensions"] == []
        await ann.req("get", "/api/extensions/todo/page", status=404)
        # shipped again: back, with what the player had
        monkeypatch.setattr(ext, "shipped", real)
        async with app.db.session() as s:
            await ext.sync_shipped(s)
            await s.commit()
        assert [e["id"] for e in (await ann.req("get", "/api/state"))["state"]["extensions"]] == ["todo"]
    run(tmp_path, scenario)


def test_switched_off_nothing_is_exposed(tmp_path):
    """Off (the default since 2026-11-29): an empty catalog, no extensions in the state, no extension tabs in the layout
    the apps get, every other route refused - while a player's rows and data stay for later."""
    async def scenario(app, c):
        ann = await user(c, "ann")
        assert (await ann.req("get", "/api/meta"))["extensions"] is False
        # what a player had from before the switch: the to-do list downloaded, its tabs placed, a task stored
        async with app.db.session() as s:
            uid = await s.scalar(select(User.id).where(User.username == "ann"))
            s.add(ext.UserExtension(user_id=uid, extension_id="todo", version="1", enabled=True))
            s.add(ext.ExtensionDoc(user_id=uid, extension_id="todo", collection="tasks", key="task001",
                                   value=json.dumps(TASK), size=10))
            st = await s.get(Settings, uid)
            st.tabs = json.dumps([{"tab": "rules"}, {"tab": "ext:todo:list"},
                                  {"id": "gd", "name": "To-do", "icon": "tab_puzzle", "show": "names",
                                   "tabs": ["ext:todo:list", "ext:todo:done"]},
                                  {"id": "gs", "name": "Social", "icon": "tab_people", "show": "both",
                                   "tabs": ["chats", "ext:todo:done", "feed"]}, {"tab": "profile"}])
            await s.commit()
        cat = await ann.req("get", "/api/extensions")
        assert cat["extensions"] == [] and cat["max_tabs"] == 99          # old Android apps: an empty catalog
        st = (await ann.req("get", "/api/state"))["state"]
        assert st["extensions"] == []
        # the extension tabs and the group of only those are gone, a mixed group keeps the rest
        assert st["settings"]["tabs"] == [{"tab": "rules"}, {"id": "gs", "name": "Social", "icon": "tab_people",
                                                                "show": "both", "tabs": ["chats", "feed"]}, {"tab": "profile"}]
        for method, path, body in [("post", "/api/extensions/todo/install", None), ("get", "/api/extensions/todo/page", None),
                                   ("put", "/api/extensions/todo", {"enabled": False}), ("delete", "/api/extensions/todo", None),
                                   ("get", f"{BASE}", None), ("get", f"{BASE}/task001", None),
                                   ("put", f"{BASE}/task002", {"value": TASK}), ("delete", f"{BASE}/task001", None)]:
            r = await ann.req(method, path, json=body, status=404)
            assert r["error"] == "Extensions are coming soon"          # ann's app speaks English
        # an old app sending its extension tabs back: they just go (no 422)
        await ann.req("put", "/api/settings", json={"tabs": [{"tab": "ext:todo:list"}, {"tab": "rules"}, {"tab": "profile"}]})
        assert (await ann.req("get", "/api/state"))["state"]["settings"]["tabs"] == [{"tab": "rules"}, {"tab": "profile"}]
        await ann.req("put", "/api/settings", json={"tabs": [{"tab": "ext:todo:list"}]})       # nothing left: the default
        assert (await ann.req("get", "/api/state"))["state"]["settings"]["tabs"] is None
        await ann.req("put", "/api/settings", json={"tabs": [{"tab": "nope"}]}, status=422)       # still checked
        # nothing was deleted: on again, it's all there
        async with app.db.session() as s:
            assert await s.scalar(select(func.count()).select_from(ext.UserExtension)) == 1
            assert await s.scalar(select(func.count()).select_from(ext.ExtensionDoc)) == 1
        app.config["EXTENSIONS"] = True
        assert (await ann.req("get", "/api/meta"))["extensions"] is True
        assert [e["id"] for e in (await ann.req("get", "/api/state"))["state"]["extensions"]] == ["todo"]
        assert (await ann.req("get", f"{BASE}/task001"))["doc"]["value"] == TASK
    run_app(tmp_path, scenario)


def test_without_extensions_keeps_a_malformed_layout_for_the_check():
    assert tablayout.without_extensions(None) is None
    assert tablayout.without_extensions(["x", {"id": "g1", "tabs": "nope"}]) == ["x", {"id": "g1", "tabs": "nope"}]
    assert tablayout.without_extensions([{"id": "g1", "tabs": []}]) == [{"id": "g1", "tabs": []}]   # empty before: stays


def test_a_tap_answers_with_its_event(tmp_path):
    """The to-do list remembers the taps it made (rules.tap -> event_id) to take them back (rules.undo)."""
    async def scenario(app, c):
        ann = await user(c, "ann")
        acc = next(r for r in (await ann.req("get", "/api/state"))["state"]["rules"] if r["kind"] == "acc")
        r = await ann.req("post", f"/api/rules/{acc['id']}/trigger", json={})
        assert r["event_id"] == r["state"]["events"][0]["id"] and r["delta"] > 0
        # the to-do widget sends its taps with an op id: a retry counts nothing new but still names the event
        first = await ann.req("post", f"/api/rules/{acc['id']}/trigger", json={"op_id": "todo-1"})
        again = await ann.req("post", f"/api/rules/{acc['id']}/trigger", json={"op_id": "todo-1"})
        assert again["duplicate"] and again["delta"] == 0 and again["event_id"] == first["event_id"]
        await ann.req("post", f"/api/events/{first['event_id']}/undo")
        back = await ann.req("post", f"/api/events/{r['event_id']}/undo")
        assert all(e["id"] != r["event_id"] for e in back["state"]["events"])
    run(tmp_path, scenario)


def test_an_extension_gives_momentum_of_its_own(tmp_path):
    """Permission "momentum" (a to-do task's own value): like a constant accelerator's tap - the daily limit, the
    history ("via To-do", undoable), an op id counts once; nobody else's extension, nothing without the download."""
    from datetime import timedelta
    from sqlalchemy import delete
    from .. import limits
    from ..db import DailyCap

    async def scenario(app, c):
        ann = await user(c, "ann")
        gain = "/api/extensions/todo/gain"
        await ann.req("post", gain, json={"amount": 50}, status=409)                     # not downloaded
        await ann.req("post", "/api/extensions/todo/install")
        r = await ann.req("post", gain, json={"amount": 49.2, "label": " Küche  putzen ", "icon": "broom", "op_id": "t1"})
        assert r["delta"] == 50 and r["state"]["momentum"] == 50 and not r["capped"]      # rounded up like an accelerator
        top = r["state"]["events"][0]
        assert top["id"] == r["event_id"] and top["kind"] == "acc" and top["label"] == "Küche putzen"
        assert top["icon"] == "broom" and top["via"] == {"de": "To-do", "en": "To-do"} and top["undoable"]
        again = await ann.req("post", gain, json={"amount": 50, "op_id": "t1"})
        assert again["duplicate"] and again["event_id"] == r["event_id"] and again["state"]["momentum"] == 50
        # no name / an icon that isn't ours: the extension's own
        r2 = await ann.req("post", gain, json={"amount": 1, "icon": "<script>"})
        assert r2["state"]["events"][0]["label"] == "To-do" and r2["state"]["events"][0]["icon"] == "check"
        hist = (await ann.req("get", "/api/events"))["events"]
        assert next(e for e in hist if e["id"] == r["event_id"])["via"]["en"] == "To-do"
        back = await ann.req("post", f"/api/events/{r['event_id']}/undo")
        assert back["state"]["momentum"] == 1
        for bad in (0, -5, 10 ** 7, "50", True, None):
            await ann.req("post", gain, json={"amount": bad}, status=422)
        # the daily limit counts it (100 today): capped, then refused
        async with app.db.session() as s:
            await s.execute(delete(DailyCap).where(DailyCap.day == limits.server_day()))
            s.add(DailyCap(day=limits.server_day(), average=0, bias=100, cap=100, players=0))
            await s.commit()
        capped = await ann.req("post", gain, json={"amount": 500})
        assert capped["capped"] and capped["delta"] == 99 and capped["state"]["limit"]["remaining"] == 0
        await ann.req("post", gain, json={"amount": 5}, status=409)

    run(tmp_path, scenario)


def test_only_with_the_permission_momentum(tmp_path, monkeypatch):
    async def scenario(app, c):
        ann = await user(c, "ann")
        await ann.req("post", "/api/extensions/todo/install")
        async with app.db.session() as s:
            e = await s.get(ext.Extension, "todo")
            m = json.loads(e.manifest)
            m["permissions"] = ["rules"]
            e.manifest = json.dumps(m)
            await s.commit()
        await ann.req("post", "/api/extensions/todo/gain", json={"amount": 5}, status=403)

    run(tmp_path, scenario)

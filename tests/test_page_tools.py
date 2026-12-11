"""Landing-page tools (mcp_http/page_tools.py), with the Scanova API faked at requests.request.

The blocks are checked against qcg-backend's own schemas (src/page_blocks/),
so a page these tools save is one the backend will publish.
"""

import json

import pytest

import scanova_api
from mcp_http import page_tools as P
from mcp_http.annotations import annotations_for
from mcp_http.dispatcher import execute_tool
from mcp_http.normalizer import normalize

KEY = "key123"


class _Resp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = {"ok": True} if body is None else body
        self.text = json.dumps(self._body)

    def json(self):
        return self._body


@pytest.fixture
def api(monkeypatch):
    calls, routes = [], {}

    def fake(method, url, headers=None, params=None, json=None, timeout=None):
        path = url.split("/", 3)[-1]
        calls.append({"method": method, "path": path, "body": json})
        answer = routes.get((method, path))
        if callable(answer):
            answer = answer(json)
        return answer if isinstance(answer, _Resp) else _Resp(body=answer)

    monkeypatch.setattr(scanova_api.requests, "request", fake)
    fake.calls, fake.routes = calls, routes
    return fake


def _page(blocks, theme_id=3, overrides=None, draft=True, category="dynamicText"):
    env = {"theme_id": theme_id, "theme_overrides": overrides or {}, "pageName": "Opening", "settings": {},
           "pages": [{"id": "main", "name": "Page 1", "type": "component", "data": {"blocks": blocks}}]}
    qr = {"qrid": "Qa1", "name": "Opening", "category": {"id": 9, "slug": category},
          "dynamic_url_object": {"complete_url": "https://scnv.io/AbC"}}
    if draft:
        return {**qr, "draft_info": json.dumps(env), "info": "[]"}
    # Published as the backend stores it: blocks under pages[].blocks, and the theme on the code, not in info.
    live = {"pageName": "Opening", "settings": {},
            "pages": [{"id": "main", "name": "Page 1", "type": "component", "blocks": blocks}]}
    return {**qr, "draft_info": None, "info": json.dumps(live), "theme_id": theme_id, "theme_overrides": overrides,
            "version": 3, "is_next_app_qr": True, "published_at": "2026-12-04T09:00:00Z"}


def _block(id_, type_, **data):
    return {"id": id_, "type": type_, "data": {**P.blocks()[type_]["defaults"], **data}}


HERO = _block("b1", "page_title", title="Our Coffee Shop Opens in Pune", subtitle="20 October")
TEXT = _block("b2", "description_box", text="<p>Freshly brewed coffee.</p>")
BUTTON = _block("b3", "button", label="Get directions", link="https://maps.example.com/x")


def _saved(api):
    patch = [c for c in api.calls if c["method"] == "PATCH" and c["path"] == "qr/Qa1/"]
    return json.loads(patch[-1]["body"]["info"]) if patch else None


@pytest.fixture
def page(api):
    api.routes[("GET", "qr/Qa1/")] = _page([HERO, TEXT, BUTTON])
    api.routes[("PATCH", "qr/Qa1/")] = lambda body: {"qrid": "Qa1", "name": body.get("name") or "Opening"}
    api.routes[("POST", "qr/Qa1/preview-token/")] = {"token": "t0k", "complete_url": "https://scnv.io/AbC"}
    return api


# ── the block catalogue ────────────────────────────────────────────────────── #

def test_catalogue_leaves_out_special_and_script_blocks():
    assert {"page_title", "button", "map", "rsvp", "menu_info", "coupon_details"} <= set(P.blocks())
    assert not {"custom_script", "auto_redirect", "intro_page", "gs1_info"} & set(P.blocks())


def test_every_blocks_defaults_pass_the_backend_schema():
    for block_type, info in P.blocks().items():
        assert P.block_problems([{"id": "b1", "type": block_type, "data": info["defaults"]}]) == [], block_type


def test_problems_name_the_block_and_field_without_noise():
    bad = {**BUTTON, "data": {**BUTTON["data"], "link": "abc"}}
    assert P.block_problems([HERO, bad]) == ["block 2 (button, id b3): link: 'abc' is not valid under any of the given schemas"]


def test_blocks_listed_for_a_category():
    general = {b["type"] for b in execute_tool("list_page_blocks", {}, KEY)["data"]}
    restaurant = {b["type"] for b in execute_tool("list_page_blocks", {"category": "restaurant"}, KEY)["data"]}
    assert "menu_info" not in general and "menu_info" in restaurant
    assert "button" in general and "button" in restaurant


# ── reading a page ─────────────────────────────────────────────────────────── #

def test_get_page_outline_and_links(page):
    out = execute_tool("get_page", {"qrid": "Qa1"}, KEY)
    assert [(b["id"], b["label"], b.get("summary")) for b in out["blocks"]] == [
        ("b1", "Page Title", "Our Coffee Shop Opens in Pune"), ("b2", "Description", "Freshly brewed coffee."), ("b3", "Button", "Get directions")]
    assert out["builder_url"] == "https://app.scanova.io/qr/Qa1/landing?draft=continue"  # opens the draft directly
    assert out["preview_url"] == "https://scnv.io/AbC?preview_token=t0k"
    assert out["has_unpublished_changes"] is True and "before_publishing" not in out
    assert normalize(out, "get_page")["ok"] is True  # lists in the result aren't a validation error


def test_a_published_page_reads_its_live_blocks_and_theme(api):
    api.routes[("GET", "qr/Qa1/")] = _page([HERO], overrides={"_v": 2, "colors": {"primary": "#0d6c6c"}}, draft=False)
    out = execute_tool("get_page", {"qrid": "Qa1"}, KEY)
    assert [b["id"] for b in out["blocks"]] == ["b1"]
    assert out["theme_id"] == 3 and out["theme_values"] == {"colors": {"primary": "#0d6c6c"}}


@pytest.fixture
def live(page):
    page.routes[("GET", "qr/Qa1/")] = _page([HERO, TEXT, BUTTON], overrides={"_v": 2, "colors": {"primary": "#123456"}}, draft=False)
    page.routes[("GET", "theme/3/")] = {"id": 3, "config_json": {"_v": 2, "effects": {"particles": True}}}
    return page


def test_editing_a_live_page_keeps_its_theme_and_blocks(live):
    execute_tool("edit_page", {"qrid": "Qa1", "changes": [{"op": "update", "block": "b1", "data": {"subtitle": "21 October"}}]}, KEY)
    draft = _saved(live)
    assert draft["theme_id"] == 3  # without it the backend publishes the page as []
    assert draft["theme_overrides"] == {"_v": 2, "colors": {"primary": "#123456"}}
    assert draft["theme_config"] == {"_v": 2, "effects": {"particles": True}}
    assert [b["id"] for b in draft["pages"][0]["data"]["blocks"]] == ["b1", "b2", "b3"]
    assert draft["pages"][0]["data"]["blocks"][0]["data"]["subtitle"] == "21 October"


def test_publishing_a_live_page_without_a_draft_keeps_its_theme_and_blocks(live):
    out = execute_tool("publish_page", {"qrid": "Qa1"}, KEY)
    patches = [c["body"] for c in live.calls if c["method"] == "PATCH"]
    draft = json.loads(patches[0]["info"])
    assert draft["theme_id"] == 3 and draft["theme_overrides"]["colors"] == {"primary": "#123456"}
    assert [b["id"] for b in draft["pages"][0]["data"]["blocks"]] == ["b1", "b2", "b3"]
    assert patches[-1] == {"publish": True} and out["published"] is True


def test_a_live_page_without_a_theme_still_sends_the_theme_key(page):
    page.routes[("GET", "qr/Qa1/")] = _page([HERO], theme_id=None, draft=False)
    execute_tool("edit_page", {"qrid": "Qa1", "changes": [{"op": "rename", "name": "Pune opening"}]}, KEY)
    draft = _saved(page)
    assert "theme_id" in draft and draft["theme_id"] is None and draft["theme_overrides"] == {}
    assert not [c for c in page.calls if c["path"].startswith("theme/")]


def test_a_theme_that_wont_load_leaves_out_only_its_values(page):
    page.routes[("GET", "qr/Qa1/")] = _page([HERO], draft=False)
    page.routes[("GET", "theme/3/")] = _Resp(404, {"detail": "Not found."})
    execute_tool("edit_page", {"qrid": "Qa1", "changes": [{"op": "rename", "name": "Pune opening"}]}, KEY)
    draft = _saved(page)
    assert draft["theme_id"] == 3 and "theme_config" not in draft
    assert [b["id"] for b in draft["pages"][0]["data"]["blocks"]] == ["b1"]


def test_a_draft_is_read_as_saved_without_loading_the_theme(page):
    execute_tool("get_page", {"qrid": "Qa1"}, KEY)
    assert not [c for c in page.calls if c["path"].startswith("theme/")]


# ── a page blanked by an earlier publish (QCG-20696) ───────────────────────── #

def _blanked(**extra):
    return {**_page([], draft=False), "info": "[]", "theme_overrides": None, **extra}


def test_a_blanked_page_can_be_read(page):
    page.routes[("GET", "qr/Qa1/")] = _blanked()
    out = execute_tool("get_page", {"qrid": "Qa1"}, KEY)
    assert "error" not in out and out["blocks"] == [] and out["theme_id"] == 3
    assert "edit_page" in out["live_page_blank"]


def test_a_blanked_page_can_be_filled_again_and_republished(page):
    page.routes[("GET", "qr/Qa1/")] = _blanked()
    out = execute_tool("edit_page", {"qrid": "Qa1", "changes": [{"op": "add", "type": "page_title", "data": {"title": "Back again"}}]}, KEY)
    assert "error" not in out and "live_page_blank" not in out
    draft = _saved(page)
    assert draft["theme_id"] == 3 and draft["pages"][0]["category"] == "dynamicText"
    assert [b["type"] for b in draft["pages"][0]["data"]["blocks"]] == ["page_title"]


def test_an_older_code_with_an_empty_page_still_points_to_the_builder(api):
    api.routes[("GET", "qr/Qa1/")] = _blanked(version=1.0, is_next_app_qr=False)
    assert "Open it once in the builder" in execute_tool("get_page", {"qrid": "Qa1"}, KEY)["error"]


def test_a_code_without_a_builder_page_points_to_the_builder(api):
    api.routes[("GET", "qr/Qa1/")] = {"qrid": "Qa1", "info": '{"url": "https://x.com"}', "category": {"slug": "url"}}
    out = execute_tool("get_page", {"qrid": "Qa1"}, KEY)
    assert "Open it once in the builder" in out["error"]


# ── creating ───────────────────────────────────────────────────────────────── #

def test_create_page_saves_a_draft_in_the_builders_format(api):
    api.routes[("GET", "theme/")] = [{"id": 7, "slug": "mine", "is_system": False}, {"id": 3, "slug": "clean", "is_system": True, "config_json": {"_v": 2, "color": {"accent": "#111111"}}}]
    api.routes[("GET", "qr/category/")] = {"Pages": [{"id": 9, "slug": "dynamicText"}, {"id": 20, "slug": "event"}]}
    api.routes[("POST", "qr/")] = lambda body: {"qrid": "Qn1", "name": body["name"], "category": {"slug": "dynamicText"}, "draft_info": body["info"]}
    out = execute_tool("create_page", {"name": "Grand opening", "blocks": [
        {"type": "page_title", "data": {"title": "We're open"}},
        {"type": "button", "data": {"label": "Directions", "link": "https://maps.example.com"}},
    ], "theme_values": {"color": {"accent": "#1F7A4D"}}}, KEY)
    post = next(c for c in api.calls if c["method"] == "POST" and c["path"] == "qr/")
    body = post["body"]
    assert (body["qr_type"], body["category"], body["is_draft"], body["name"]) == ("dy", 9, True, "Grand opening")
    env = json.loads(body["info"])
    assert env["theme_id"] == 3  # the first system theme, never another account's
    assert env["theme_config"] == {"_v": 2, "color": {"accent": "#111111"}}  # what the draft preview draws with
    assert env["theme_overrides"] == {"color": {"accent": "#1F7A4D"}, "_v": 2}
    blocks = env["pages"][0]["data"]["blocks"]
    assert [b["type"] for b in blocks] == ["page_title", "button"]
    assert all(b["id"].startswith("b") for b in blocks) and blocks[0]["data"]["align"] == "center"  # defaults kept
    assert out["created"] is True and [b["type"] for b in out["blocks"]] == ["page_title", "button"]


def test_create_page_from_a_template(api):
    api.routes[("GET", "page-template/wed-royal-affair/")] = {"slug": "wed-royal-affair", "theme": {"id": 11, "slug": "noir"}, "blocks_json": {
        "theme_overrides": {}, "pages": [{"data": {"blocks": [{"type": "page_title", "data": {"title": "You're Invited"}}]}}]}}
    api.routes[("GET", "qr/category/")] = [{"id": 14, "slug": "wedding"}]
    api.routes[("POST", "qr/")] = lambda body: {"qrid": "Qn2", "category": {"slug": "wedding"}}
    execute_tool("create_page", {"name": "Our wedding", "category": "wedding", "template": "wed-royal-affair"}, KEY)
    env = json.loads(next(c for c in api.calls if c["path"] == "qr/")["body"]["info"])
    assert env["theme_id"] == 11 and env["pages"][0]["data"]["blocks"][0]["data"]["title"] == "You're Invited"
    assert env["pages"][0]["category"] == "wedding"


def test_create_page_refuses_a_block_from_another_category(api):
    out = execute_tool("create_page", {"blocks": [{"type": "menu_info"}]}, KEY)
    assert "only goes on restaurant pages" in out["error"]
    assert not [c for c in api.calls if c["method"] == "POST"]


# ── changing ───────────────────────────────────────────────────────────────── #

def test_add_update_move_remove_in_one_go(page):
    out = execute_tool("edit_page", {"qrid": "Qa1", "changes": [
        {"op": "add", "type": "map", "after": "b1", "data": {"title": "Find us"}},
        {"op": "update", "block": "b1", "data": {"subtitle": "Sunday 20 October, 8am"}},
        {"op": "move", "block": "b3", "position": 1},
        {"op": "remove", "block": "description_box"},
    ]}, KEY)
    blocks = _saved(page)["pages"][0]["data"]["blocks"]
    assert [b["type"] for b in blocks] == ["button", "page_title", "map"]
    assert blocks[1]["data"] == {**HERO["data"], "subtitle": "Sunday 20 October, 8am"}
    assert out["changed"][0].startswith("added Map") and out["has_unpublished_changes"] is True
    patch = next(c for c in page.calls if c["method"] == "PATCH")
    assert patch["body"]["is_draft"] is True and "publish" not in patch["body"]


def test_a_failed_change_saves_nothing(page):
    out = execute_tool("edit_page", {"qrid": "Qa1", "changes": [
        {"op": "remove", "block": "b2"},
        {"op": "update", "block": "nope", "data": {}},
    ]}, KEY)
    assert "Change 2 (update)" in out["error"] and "Nothing was changed" in out["error"]
    assert _saved(page) is None and len(out["blocks"]) == 3


def test_limits_and_categories_hold(page):
    out = execute_tool("edit_page", {"qrid": "Qa1", "changes": [{"op": "add", "type": "page_title"}]}, KEY)
    assert "most Page Title blocks" in out["error"]
    out = execute_tool("edit_page", {"qrid": "Qa1", "changes": [{"op": "add", "type": "rsvp"}]}, KEY)
    assert "only goes on wedding, event pages" in out["error"]
    assert _saved(page) is None


def test_null_removes_a_field(page):
    execute_tool("edit_page", {"qrid": "Qa1", "changes": [{"op": "update", "block": "b1", "data": {"subtitle": None}}]}, KEY)
    assert "subtitle" not in _saved(page)["pages"][0]["data"]["blocks"][0]["data"]


def test_switching_theme_and_theme_values(page):
    page.routes[("GET", "theme/forest/")] = {"id": 21, "slug": "forest", "name": "Forest", "config_json": {"_v": 2, "color": {"accent": "#2E7D32"}}}
    execute_tool("edit_page", {"qrid": "Qa1", "changes": [
        {"op": "theme", "theme": "forest"},
        {"op": "theme_values", "values": {"color": {"accent": "#1F7A4D"}, "radius": {"button": "999px"}}},
    ]}, KEY)
    env = _saved(page)
    assert env["theme_id"] == 21
    assert env["theme_config"]["color"]["accent"] == "#2E7D32"
    assert env["theme_overrides"] == {"color": {"accent": "#1F7A4D"}, "radius": {"button": "999px"}, "_v": 2}


def test_bad_theme_values_are_refused(page):
    out = execute_tool("edit_page", {"qrid": "Qa1", "changes": [{"op": "theme_values", "values": {"color": {"accent": "green"}}}]}, KEY)
    assert "color.accent" in out["error"] and _saved(page) is None


def test_template_look_keeps_the_blocks_unless_asked(page):
    page.routes[("GET", "page-template/evt-neon/")] = {"theme": {"id": 30, "config_json": {"_v": 2, "effects": {"particles": True}}}, "blocks_json": {"theme_overrides": {"_v": 2, "color": {"accent": "#FF00AA"}},
        "pages": [{"data": {"blocks": [{"type": "page_title", "data": {"title": "Neon night"}}]}}]}}
    execute_tool("edit_page", {"qrid": "Qa1", "changes": [{"op": "template", "template": "evt-neon"}]}, KEY)
    env = _saved(page)
    assert env["theme_id"] == 30 and env["theme_overrides"]["color"]["accent"] == "#FF00AA"
    assert env["theme_config"] == {"_v": 2, "effects": {"particles": True}}
    assert [b["id"] for b in env["pages"][0]["data"]["blocks"]] == ["b1", "b2", "b3"]
    execute_tool("edit_page", {"qrid": "Qa1", "changes": [{"op": "template", "template": "evt-neon", "keep_content": False}]}, KEY)
    assert [b["data"]["title"] for b in _saved(page)["pages"][0]["data"]["blocks"]] == ["Neon night"]


def test_rename_updates_the_codes_name(page):
    out = execute_tool("edit_page", {"qrid": "Qa1", "changes": [{"op": "rename", "name": "Pune opening"}]}, KEY)
    patch = next(c for c in page.calls if c["method"] == "PATCH")
    assert patch["body"]["name"] == "Pune opening" and out["name"] == "Pune opening"


# ── publishing and previews ────────────────────────────────────────────────── #

def test_publish_refuses_a_page_that_wont_pass(page):
    page.routes[("GET", "qr/Qa1/")] = _page([{**BUTTON, "data": {**BUTTON["data"], "link": "abc"}}])
    out = execute_tool("publish_page", {"qrid": "Qa1"}, KEY)
    assert "can't be published yet" in out["error"] and "link" in out["error"]
    assert not [c for c in page.calls if c["method"] == "PATCH"]


def test_publish_promotes_the_draft(page):
    page.routes[("PATCH", "qr/Qa1/")] = {"qrid": "Qa1", "dynamic_url_object": {"complete_url": "https://scnv.io/AbC"}}
    out = execute_tool("publish_page", {"qrid": "Qa1", "custom_domain_id": 4}, KEY)
    assert page.calls[-1]["body"] == {"publish": True, "custom_domain": 4}
    assert out == {"qrid": "Qa1", "published": True, "page_url": "https://scnv.io/AbC", "builder_url": "https://app.scanova.io/qr/Qa1/landing"}


def test_preview_image_when_the_backend_has_one(page):
    page.routes[("POST", "qr/Qa1/preview-image/")] = {"status": "warming"}
    assert "starting" in execute_tool("get_page_preview", {"qrid": "Qa1", "image": True}, KEY)["image_status"]
    page.routes[("POST", "qr/Qa1/preview-image/")] = {"image": "data:image/jpeg;base64,AAA"}
    assert execute_tool("get_page_preview", {"qrid": "Qa1", "image": True}, KEY)["image"].startswith("data:image/jpeg")
    page.routes[("POST", "qr/Qa1/preview-image/")] = _Resp(404, {"detail": "Not found."})
    out = execute_tool("get_page_preview", {"qrid": "Qa1", "image": True}, KEY)
    assert out["preview_url"].endswith("preview_token=t0k") and "image" not in out


# ── guards ─────────────────────────────────────────────────────────────────── #

@pytest.mark.parametrize("tool", sorted(P.PAGE_TOOL_NAMES))
def test_no_api_key_calls_nothing(api, tool):
    assert "error" in execute_tool(tool, {"qrid": "Qa1", "type": "button", "theme": "x", "template": "x", "changes": []}, None)
    assert api.calls == []


def test_ids_must_be_one_path_segment(api):
    assert execute_tool("get_page", {"qrid": "Qa/../../x"}, KEY)["error"] == {"qrid": ["Not a valid id."]}
    assert execute_tool("get_page_theme", {"theme": "1?x=1"}, KEY)["error"] == {"theme": ["Not a valid id."]}
    assert api.calls == []
    api.routes[("GET", "qr/Qa1/")] = _page([HERO])
    out = execute_tool("edit_page", {"qrid": "Qa1", "changes": [{"op": "theme", "theme": "../user"}]}, KEY)
    assert "theme's id or slug" in out["error"]
    assert [c["path"] for c in api.calls] == ["qr/Qa1/"]


def test_safety_classes():
    for name in ("list_page_blocks", "get_page_block", "list_page_themes", "get_page_theme", "get_page_template", "get_page", "get_page_preview"):
        assert annotations_for(name)["readOnlyHint"] is True, name
    for name in ("create_page", "edit_page"):
        assert annotations_for(name)["destructiveHint"] is False, name
    assert annotations_for("publish_page")["destructiveHint"] is True


def test_several_block_types_in_one_call(api):
    out = execute_tool("get_page_block", {"types": ["page_title", "map", "nope", "map"]}, KEY)
    assert [b["type"] for b in out["data"]] == ["page_title", "map"] and out["unknown"] == ["nope"]
    assert out["data"][1]["data_schema"] is not None
    assert execute_tool("get_page_block", {"type": "button"}, KEY)["type"] == "button"
    assert "required" in execute_tool("get_page_block", {}, KEY)["error"]["type"][0]
    assert "isn't a page block" in execute_tool("get_page_block", {"types": ["nope"]}, KEY)["error"]


def test_template_list_is_slim(api):
    api.routes[("GET", "page-template/")] = {"count": 1, "results": [{
        "slug": "wed-royal-affair", "name": "Royal Affair", "description": "Formal", "category": {"slug": "wedding", "name": "Wedding"},
        "theme": {"id": 11, "slug": "noir", "name": "Noir", "config_json": {"_v": 2, "color": {"accent": "#c9a86a"}}},
        "blocks_json": {"pages": [{"data": {"blocks": [{"type": "page_title", "data": {"title": "x" * 5000}}, {"type": "rsvp", "data": {}}]}}]},
        "filter_tags": ["wedding"], "accent_color": "#c9a86a", "is_premium": False, "is_system": True,
    }]}
    out = execute_tool("list_page_templates", {}, KEY)
    t = out["data"][0] if "data" in out else out["results"][0]
    assert t == {"slug": "wed-royal-affair", "name": "Royal Affair", "description": "Formal", "category": "wedding",
                 "theme": {"id": 11, "slug": "noir", "name": "Noir"}, "blocks": ["page_title", "rsvp"], "tags": ["wedding"],
                 "accent_color": "#c9a86a", "premium": False, "mine": False}


def test_block_schema_is_compact_but_complete():
    d = P._block_info("button")["data_schema"]
    assert {"label", "link", "type"} <= set(d["properties"]) and d["required"] == ["label", "link"]
    assert not {"cardStyle", "layout"} & set(d["properties"])


# ── upload_media ───────────────────────────────────────────────────────────── #

import base64 as _b64

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


@pytest.fixture
def upload(monkeypatch):
    calls = []

    def fake(method, url, headers=None, files=None, timeout=None, **kw):
        calls.append({"method": method, "path": url.split("/", 3)[-1], "headers": headers, "files": files})
        return _Resp(status=201, body={"id": 7, "file": "https://media.scanova.io/u/hero.png", "file_name": "hero.png", "mime_type": "image/png", "file_type": "image", "size": 40, "user": 99})

    monkeypatch.setattr(scanova_api.requests, "request", fake)
    return calls


def test_upload_media_sends_the_file_as_multipart_as_the_caller(upload):
    out = execute_tool("upload_media", {"file_name": "hero.png", "content_base64": _b64.b64encode(PNG).decode()}, KEY)
    assert out == {"id": 7, "file": "https://media.scanova.io/u/hero.png", "file_name": "hero.png", "mime_type": "image/png", "file_type": "image", "size": 40}
    call = upload[-1]
    assert (call["method"], call["path"]) == ("POST", "media/")
    assert call["headers"] == {"Authorization": KEY}
    assert call["files"] == {"upload": ("hero.png", PNG, "image/png")}


def test_upload_media_checks_what_it_sends(upload):
    enc = lambda b: _b64.b64encode(b).decode()
    assert "Only PNG" in execute_tool("upload_media", {"file_name": "x.svg", "content_base64": enc(b"<svg/>")}, KEY)["error"]
    assert "isn't a PNG" in execute_tool("upload_media", {"file_name": "x.png", "content_base64": enc(b"%PDF-1.4 hi")}, KEY)["error"]
    assert execute_tool("upload_media", {"file_name": "x.png", "content_base64": "not base64!!"}, KEY)["error"] == {"content_base64": ["Not valid base64."]}
    assert execute_tool("upload_media", {"file_name": "x.png", "content_base64": ""}, KEY)["error"] == {"content_base64": ["This field is required."]}
    big = PNG + b"\x00" * (P.MAX_UPLOAD_BYTES)
    assert "over 10 MB" in execute_tool("upload_media", {"file_name": "x.png", "content_base64": enc(big)}, KEY)["error"]
    assert execute_tool("upload_media", {"file_name": "x.png"}, KEY)["error"] == {"content_base64": ["This field is required."]}
    assert upload == []
    # A path in the name is dropped; the extension follows the real type.
    execute_tool("upload_media", {"file_name": "../../etc/passwd", "content_base64": enc(PNG), "mime_type": "image/png"}, KEY)
    assert upload[-1]["files"]["upload"][0] == "passwd.png"
    assert "error" in execute_tool("upload_media", {"file_name": "a.png", "content_base64": enc(PNG)}, None)


def test_upload_media_is_additive_and_in_pages():
    from mcp_http.toolsets import toolset_for
    a = annotations_for("upload_media")
    assert a["readOnlyHint"] is False and a["destructiveHint"] is False
    assert toolset_for("upload_media") == "pages"

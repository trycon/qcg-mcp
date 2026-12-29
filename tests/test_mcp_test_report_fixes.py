"""Fixes from the QCG-21110 MCP test report: upstream errors kept (401 → HTTP 401), plain-text successes, tags,
AI page HTML, create_page's client header, page categories, the logo object, analytics counts, output size,
texts, and delete_form_notification. The Scanova API is faked at requests; nothing leaves the process."""

import json

import pytest

import analytics
import mcp_http.sdk_server as sdk_server
import qrcode
import scanova_api
from api_response import api_result
from cloud_server import _auth_failed
from conftest import CLIENT_META, MODERN, post
from design import DESIGN_OPTIONS, build_pattern_info, extract_design_args
from design_checks import check_design, logo_shape_problem
from mcp_http.ai_page_tools import _html_of
from mcp_http.dispatcher import execute_tool
from mcp_http.normalizer import normalize
from mcp_http.page_tools import PAGE_CATEGORIES
from mcp_http.registry import list_mcp_tools

KEY = "key123"


class _Resp:
    def __init__(self, status=200, body=None, text=None, content=None, headers=None):
        self.status_code = status
        self._body = body
        self.text = text if text is not None else (json.dumps(body) if body is not None else "")
        self.content = content if content is not None else self.text.encode()
        self.headers = headers or {"content-type": "application/json"}
        self.ok = 200 <= status < 300

    def json(self):
        if self._body is None:
            raise ValueError("not JSON")
        return self._body


@pytest.fixture
def api(monkeypatch):
    """scanova_api.scanova's requests, answered from `routes` by (method, path); every call recorded."""
    calls, routes = [], {}

    def fake(method, url, headers=None, params=None, json=None, timeout=None):
        path = url.split("/", 3)[-1]
        calls.append({"method": method, "path": path, "params": params or {}, "body": json, "headers": headers or {}})
        answer = routes.get((method, path))
        return answer if isinstance(answer, _Resp) else _Resp(body={"ok": True} if answer is None else answer)

    monkeypatch.setattr(scanova_api.requests, "request", fake)
    fake.calls, fake.routes = calls, routes
    return fake


def _tool(name, args):
    return normalize(execute_tool(name, args, KEY), name)


UNAUTHORIZED = _Resp(401, {"detail": "Invalid token."})


# ── 1. lookups keep the upstream error ─────────────────────────────────────── #

@pytest.mark.parametrize("tool,args,route", [
    ("get_page", {"qrid": "Qa1"}, ("GET", "qr/Qa1/")),
    ("edit_page", {"qrid": "Qa1", "changes": [{"op": "rename", "name": "X"}]}, ("GET", "qr/Qa1/")),
    ("publish_page", {"qrid": "Qa1"}, ("GET", "qr/Qa1/")),
    ("get_page_theme", {"theme": "calm"}, ("GET", "theme/calm/")),
    ("get_page_template", {"template": "menu"}, ("GET", "page-template/menu/")),
    ("create_page", {"template": "menu"}, ("GET", "page-template/menu/")),
    ("create_page", {"blocks": [{"type": "page_title", "data": {"title": "Hi"}}], "theme": "calm"}, ("GET", "theme/calm/")),
    ("get_ai_page", {"qrid": "Qa1"}, ("GET", "qr/Qa1/")),
    ("save_ai_page", {"qrid": "Qa1", "html": "<html></html>", "prompt": "p"}, ("GET", "qr/Qa1/")),
])
def test_a_rejected_sign_in_stays_a_401(api, tool, args, route):
    api.routes[route] = UNAUTHORIZED
    out = _tool(tool, args)
    assert out["ok"] is False and out["status_code"] == 401


def test_create_page_keeps_a_401_from_the_categories(api):
    api.routes[("GET", "theme/calm/")] = {"id": 3, "name": "Calm", "config_json": {}}
    api.routes[("GET", "qr/category/")] = UNAUTHORIZED
    out = _tool("create_page", {"theme": "calm", "blocks": [{"type": "page_title", "data": {"title": "Hi"}}]})
    assert out["status_code"] == 401


def test_save_ai_page_keeps_a_401_from_the_categories(api):
    api.routes[("POST", "ai-assistance/qr-sessions/external/")] = {"session_id": 1, "version_number": 1}
    api.routes[("GET", "qr/category/")] = UNAUTHORIZED
    out = _tool("save_ai_page", {"html": "<html></html>", "prompt": "p"})
    assert out["status_code"] == 401


def test_a_missing_code_is_still_not_found(api):
    api.routes[("GET", "qr/Qa1/")] = _Resp(404, {"detail": "Not found."})
    for tool in ("get_page", "get_ai_page"):
        out = _tool(tool, {"qrid": "Qa1"})
        assert out["status_code"] == 404 and "no QR code" in out["error"]
    out = _tool("save_ai_page", {"qrid": "Qa1", "html": "<html></html>", "prompt": "p"})
    assert out["status_code"] == 404  # was forced to 400


def _call(name="list_folders"):
    headers = {"accept": "application/json", "mcp-protocol-version": MODERN, "mcp-method": "tools/call",
               "mcp-name": name, "authorization": "old-token"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": {}, "_meta": CLIENT_META}}
    return post(body, headers)


def test_a_tool_call_with_a_rejected_token_answers_http_401(monkeypatch):
    monkeypatch.setattr(sdk_server, "execute_tool", lambda name, args, key: {"error": {"detail": "Invalid token."}, "status_code": 401})
    resp = _call()
    assert resp.status_code == 401
    challenge = resp.headers["www-authenticate"]
    assert 'error="invalid_token"' in challenge and "resource_metadata=" in challenge
    result = resp.json()["result"]  # the tool error is kept
    assert result["isError"] is True and result["structuredContent"]["code"] == "auth_failed"


def test_other_tool_errors_stay_http_200(monkeypatch):
    monkeypatch.setattr(sdk_server, "execute_tool", lambda name, args, key: {"error": "gone", "status_code": 404})
    resp = _call()
    assert resp.status_code == 200 and "www-authenticate" not in resp.headers


def test_auth_failed_reads_only_a_tool_result():
    assert _auth_failed(json.dumps({"result": {"structuredContent": {"code": "auth_failed"}}}).encode())
    assert not _auth_failed(json.dumps([{"result": {"structuredContent": {"code": "auth_failed"}}}]).encode())
    assert not _auth_failed(b"not json")


# ── 2. a plain-text 2xx is a success ───────────────────────────────────────── #

def test_plain_text_success():
    assert api_result(_Resp(200, text="Tags updated")) == {"ok": True, "message": "Tags updated"}
    out = normalize("Tags updated", "update_qr_tags")
    assert out["ok"] is True and out["data"] == {"ok": True, "message": "Tags updated"}


# ── 3. tags ────────────────────────────────────────────────────────────────── #

def test_a_2xx_body_of_lists_is_not_a_validation_error():
    out = normalize({"tags": ["summer", "menu"]}, "update_qr_tags")
    assert out["ok"] is True
    assert normalize({"name": ["This field is required."], "status_code": 400}, "create_folder")["ok"] is False


def test_update_qr_tags_reports_the_codes_real_tags(api):
    api.routes[("PATCH", "qr/Qa/tags/")] = {"tags": "Summer, menu"}
    api.routes[("GET", "qr/Qa/")] = {"qrid": "Qa", "tags_list": ["summer", "menu"]}
    out = _tool("update_qr_tags", {"qrid": "Qa", "tags": ["Summer", "menu"]})
    assert out["ok"] is True and out["data"] == {"qrid": "Qa", "tags": ["summer", "menu"]}
    assert [c["method"] for c in api.calls] == ["PATCH", "GET"]


# ── 4. AI page HTML ────────────────────────────────────────────────────────── #

@pytest.mark.parametrize("info", [
    {"pages": [{"type": "ai", "data": {"html": "<p>A</p>"}}]},
    {"page": {"html": "<p>A</p>"}},
    {"full_html_page": "<p>A</p>"},
])
def test_ai_page_html_wherever_it_is_kept(info):
    assert _html_of(json.dumps(info)) == "<p>A</p>"


# ── 5. create_page's client header ─────────────────────────────────────────── #

def test_only_create_pages_create_call_says_it_is_the_next_app(api):
    api.routes[("GET", "theme/calm/")] = {"id": 3, "name": "Calm", "config_json": {}}
    api.routes[("GET", "qr/category/")] = [{"id": 9, "slug": "dynamicText"}]
    api.routes[("POST", "qr/")] = {"qrid": "Qn", "name": "Landing Page", "category": {"slug": "dynamicText"}}
    _tool("create_page", {"theme": "calm", "blocks": [{"type": "page_title", "data": {"title": "Hi"}}]})
    marked = [(c["method"], c["path"]) for c in api.calls if c["headers"].get("X-Qcg-Client") == "next"]
    assert marked == [("POST", "qr/")]


# ── 6. page categories point to create_page ────────────────────────────────── #

@pytest.mark.parametrize("category,slug", [(9, "dynamicText"), (24, "businessCard"), (25, "restaurant"), (44, "restaurant"), (27, "realEstate"), (13, "document"), (15, "sMedia"), (16, "audio")])
def test_page_categories_point_to_create_page(api, category, slug):
    out = execute_tool("create_qr_code", {"params": {"category": category, "name": "x", "info": "{}"}}, KEY)
    assert "create_page" in out["error"] and f'"{slug}"' in out["error"]
    assert qrcode.get_qr_category_fields(category)["use_create_page"] == slug
    assert api.calls == []


@pytest.mark.parametrize("category", [28, 31])
def test_other_blocked_categories_point_to_the_app(api, category):
    out = execute_tool("create_qr_code", {"params": {"category": category, "name": "x", "info": "{}"}}, KEY)
    assert "Scanova application" in out["error"]


def test_an_image_code_is_no_longer_blocked():
    from mcp_http.dispatcher import CATEGORIES_REQUIRING_SCANOVA_APP
    assert 19 not in CATEGORIES_REQUIRING_SCANOVA_APP and 19 not in qrcode.PAGE_BUILDER_CATEGORIES


def _media_page(api, category, cat_id):
    api.routes[("GET", "theme/calm/")] = {"id": 3, "name": "Calm", "config_json": {}}
    api.routes[("GET", "qr/category/")] = [{"id": cat_id, "slug": category}]
    api.routes[("POST", "qr/")] = {"qrid": "Qm", "name": "Menu", "category": {"slug": category}}


@pytest.mark.parametrize("category,cat_id,block", [("document", 13, "document_viewer"), ("audio", 16, "audio_player")])
def test_a_document_or_audio_page_is_its_media_page_type_with_the_uploaded_files(api, category, cat_id, block):
    _media_page(api, category, cat_id)
    files = [{"url": "https://media.example.com/menu.pdf", "name": "Menu"}]
    _tool("create_page", {"category": category, "theme": "calm", "blocks": [{"type": block, "data": {"files": files}}]})
    post = next(c for c in api.calls if (c["method"], c["path"]) == ("POST", "qr/"))
    env = json.loads(post["body"]["info"])
    assert post["body"]["category"] == cat_id
    assert env["pages"][0]["type"] == category
    assert env["pages"][0]["data"]["blocks"][0]["type"] == block
    assert env["pages"][0]["data"]["blocks"][0]["data"]["files"] == files


@pytest.mark.parametrize("category,cat_id", [("document", 13), ("audio", 16)])
def test_a_document_or_audio_page_without_files_is_refused_before_anything_is_made(api, category, cat_id):
    _media_page(api, category, cat_id)
    out = _tool("create_page", {"category": category, "theme": "calm", "blocks": [{"type": "page_title", "data": {"title": "Hi"}}]})
    assert "data.files" in out["error"] and "Nothing was created" in out["error"]
    assert not any(c["method"] == "POST" for c in api.calls)


def test_a_social_media_page_is_an_ordinary_page(api):
    _media_page(api, "sMedia", 15)
    _tool("create_page", {"category": "sMedia", "theme": "calm", "blocks": [{"type": "social_media_profiles", "data": {}}]})
    post = next(c for c in api.calls if (c["method"], c["path"]) == ("POST", "qr/"))
    assert json.loads(post["body"]["info"])["pages"][0]["type"] == "component"


def test_link_page_is_not_a_create_page_category():
    assert "linkPage" not in PAGE_CATEGORIES


# ── 7. the logo object ─────────────────────────────────────────────────────── #

def test_logo_is_written_as_an_object():
    pi = json.loads(build_pattern_info(logo_url="https://cdn.example.com/logo.png", error_correction="H"))
    logo = pi["dataInfo"]["logo"]
    assert logo["url"] == "https://cdn.example.com/logo.png" and logo["source"] == "logo"
    assert logo_shape_problem(logo) is None


def test_an_existing_logo_is_kept_and_a_legacy_string_converted():
    kept = {"source": "upload", "url": "https://cdn.example.com/a.png", "size": 40, "margin": 1}
    args = extract_design_args({"dataInfo": {"logo": kept}})
    assert json.loads(build_pattern_info(**args))["dataInfo"]["logo"] == kept
    args = extract_design_args({"dataInfo": {"logo": "https://cdn.example.com/a.png"}})
    assert json.loads(build_pattern_info(**args))["dataInfo"]["logo"]["url"] == "https://cdn.example.com/a.png"
    moved = json.loads(build_pattern_info(logo=kept, logo_url="https://cdn.example.com/b.png"))["dataInfo"]["logo"]
    assert moved == {**kept, "url": "https://cdn.example.com/b.png"}


@pytest.mark.parametrize("logo", [
    "https://cdn.example.com/a.png",
    {"url": "http://cdn.example.com/a.png"},
    {"url": "https://cdn.example.com/a.png?x=1"},
    {"url": "https://cdn.example.com/a.png", "size": 0},
    {"url": "https://cdn.example.com/a.png", "source": "camera"},
    {"url": "https://cdn.example.com/a.png", "colour": "#000"},
])
def test_a_logo_scanova_would_refuse_fails_the_checks(logo):
    checks = check_design({"dataInfo": {"logo": logo}, "errorCorrection": "H"})
    assert any(c["check"] == "logo_shape" and c["level"] == "fail" for c in checks)


def test_info_and_pattern_info_objects_are_sent_as_json_strings(monkeypatch):
    sent = {}

    def fake(url, headers=None, json=None, **kw):
        sent.update(json)
        return _Resp(200, {"qrid": "Qa"})

    monkeypatch.setattr(qrcode.requests, "post", fake)
    monkeypatch.setattr(qrcode.requests, "patch", fake)
    qrcode.create_qr_code({"category": 1, "info": {"type": "url"}, "pattern_info": {"dataInfo": {}}}, api_key=KEY)
    assert sent["info"] == '{"type": "url"}' and sent["pattern_info"] == '{"dataInfo": {}}'
    sent.clear()
    qrcode.update_qr_code("Qa", {"info": {"type": "url"}, "pattern_info": {"dataInfo": {}}}, api_key=KEY)
    assert sent["info"] == '{"type": "url"}' and sent["pattern_info"] == '{"dataInfo": {}}'


# ── 8. the account scan breakdown has no 200-code cap ──────────────────────── #

def test_account_scan_breakdown_asks_for_the_overview(monkeypatch):
    seen = {}

    def fake(url, headers=None, params=None, json=None, **kw):
        seen.update(params)
        return _Resp(200, {"count": 1})

    monkeypatch.setattr(analytics.requests, "post", fake)
    analytics.get_account_scan_breakdown(["qr"], "2026-11-01", "2026-11-30", api_key=KEY)
    assert seen["all"] == "true" and seen["overview"] == "true"


# ── 9. output size ─────────────────────────────────────────────────────────── #

def test_success_has_no_raw_copy_and_json_strings_come_back_parsed():
    out = normalize({"qrid": "Qa", "info": '{"type": "url"}'}, "retrieve_qr_code")
    assert "raw" not in out
    assert out["data"] == {"qrid": "Qa", "info": {"type": "url"}}
    assert "raw" in normalize({"error": "gone", "status_code": 404}, "retrieve_qr_code")


@pytest.mark.parametrize("size,inline", [(1000, True), (60 * 1024, False)])
def test_download_inlines_only_small_files(monkeypatch, size, inline):
    monkeypatch.setattr(qrcode.requests, "get", lambda *a, **kw: _Resp(200, content=b"x" * size, text="", headers={"content-type": "image/png"}))
    out = qrcode.download_qr_code("Qa", api_key=KEY)
    assert ("data_base64" in out) is inline
    assert out["size_bytes"] == size
    if not inline:
        assert "/qr/Qa" in out["note"]


def test_download_returns_the_apis_link(monkeypatch):
    monkeypatch.setattr(qrcode.requests, "get", lambda *a, **kw: _Resp(200, {"url": "https://files.example.com/qa.png"}))
    assert qrcode.download_qr_code("Qa", api_key=KEY) == {"success": True, "download_url": "https://files.example.com/qa.png"}


# ── 10. counts follow QR_COUNT_RULE ────────────────────────────────────────── #

def test_health_total_is_the_qr_code_count(api, monkeypatch):
    monkeypatch.setattr("mcp_http.more_tools.qr_code_counts", lambda k: {"qr_codes": 22, "drafts": 4, "published": 18})
    api.routes[("GET", "qr/health/")] = {"summary": {"totalQrs": 17, "issueCount": 0}, "issues": []}
    out = _tool("get_qr_health", {})["data"]
    assert out["summary"]["totalQrs"] == 22 and out["summary"]["qrsChecked"] == 17
    assert out["qr_code_counts"]["drafts"] == 4


def test_top_codes_report_the_qr_code_count(api, monkeypatch):
    monkeypatch.setattr("mcp_http.more_tools.qr_code_counts", lambda k: {"qr_codes": 22, "drafts": 4, "published": 18})
    api.routes[("POST", "analytics/qr/")] = {"qr": [["Menu", 5]], "qr_meta": {"Menu": {"qrid": "Qa"}}}
    out = _tool("top_qr_codes_by_scans", {"days": 7})["data"]
    assert out["qr_code_counts"]["qr_codes"] == 22


# ── 11. texts and schemas ──────────────────────────────────────────────────── #

def _descriptor(name):
    return next(t for t in list_mcp_tools() if t["name"] == name)


def test_texts():
    assert "Trash" in _descriptor("delete_qr_code")["description"]
    assert _descriptor("update_user_role")["inputSchema"]["properties"]["access_level"]["type"] == "integer"
    assert "get_design_docs" not in json.dumps(DESIGN_OPTIONS)


# ── 12. delete_form_notification ───────────────────────────────────────────── #

def test_delete_form_notification(api):
    api.routes[("DELETE", "forms/notification/7/")] = _Resp(204, text="")
    out = _tool("delete_form_notification", {"notification_id": 7})
    assert out["ok"] is True
    assert (api.calls[0]["method"], api.calls[0]["path"]) == ("DELETE", "forms/notification/7/")
    assert _descriptor("delete_form_notification")["annotations"]["destructiveHint"] is True

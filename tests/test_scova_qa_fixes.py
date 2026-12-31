"""QCG-21110 Scova QA batch (qcg-mcp side): duplicate, create with a design and read-back, frames and their default
texts, plan limits by name, payments' paid amount, downloads, short-link change, modes per type, broken links and
create_folder moving codes in. The Scanova API is faked throughout; nothing goes out."""

import json

import pytest

import billing
import mcp_http.dispatcher as dispatcher
import qr_categories
import qrcode
import scanova_api
from api_response import error_text
from design import FRAME_TEXTS, build_pattern_info, design_summary, extract_design_args, frame_problem, logo_problem
from mcp_http.dispatcher import execute_tool
from url_check import info_url_problem, url_problem

KEY = "key123"


class _Resp:
    def __init__(self, status=200, body=None, content=b"", headers=None):
        self.status_code = status
        self._body = {"ok": True} if body is None else body
        self.text = json.dumps(self._body)
        self.content = content
        self.headers = headers or {"content-type": "application/json"}

    def json(self):
        return self._body


@pytest.fixture
def api(monkeypatch):
    """scanova() calls, answered in order by `answers` (path → body, or a list of bodies for repeated paths)."""
    calls, answers = [], {}

    def fake(method, url, headers=None, params=None, json=None, timeout=None):
        path = url.split("/", 3)[-1]
        calls.append({"method": method, "path": path, "params": params or {}, "body": json})
        answer = answers.get((method, path), answers.get(path))
        if isinstance(answer, list):
            answer = answer.pop(0)
        if isinstance(answer, _Resp):
            return answer
        return _Resp(body=answer if answer is not None else {"ok": True})

    monkeypatch.setattr(scanova_api.requests, "request", fake)
    fake.calls, fake.answers = calls, answers
    return fake


# ── errors are readable (A9) ──────────────────────────────────────────────── #

def test_error_text_flattens_drf_errors():
    long = "'https://x.io/logo.webp' does not match '^https://...'\n\nFailed validating 'pattern' in schema"
    assert error_text({"pattern_info": [long]}) == "pattern_info: 'https://x.io/logo.webp' does not match '^https://...'"
    assert error_text({"error": {"detail": "Not found."}, "status_code": 404}) == "Not found."


# ── frames (A13) ──────────────────────────────────────────────────────────── #

def test_frame_without_text_saves_its_default_text():
    pi = json.loads(build_pattern_info(frame_id=1, frame_category="url"))
    assert pi["frame"]["textConfig"]["text"] == FRAME_TEXTS["url"][1][0] == "Our Website"
    assert "fontSize" in pi["frame"]["textConfig"]


def test_frame_text_is_kept_and_round_trips():
    pi = json.loads(build_pattern_info(frame_id=2, frame_category="url", frame_text="Scan me"))
    assert pi["frame"]["textConfig"]["text"] == "Scan me"
    assert extract_design_args(pi)["frame_text"] == "Scan me"


def test_frame_without_text_gets_no_text_config():
    pi = json.loads(build_pattern_info(frame_id=5, frame_category="url"))
    assert "textConfig" not in pi["frame"]


def test_frame_problem_uses_the_real_ranges():
    assert frame_problem(11, "url", None) is None  # url frames go to 11, not 5
    assert "1 to 11" in frame_problem(12, "url", None)
    assert "has no text" in frame_problem(5, "url", "Scan me")
    assert frame_problem(30, "mixedCategory", None) is None


def test_logo_problem():
    assert logo_problem("https://cdn.example.com/logo.png") is None
    assert "png" in logo_problem("https://cdn.example.com/logo.webp")
    assert logo_problem("") is None


def test_design_options_list_frames_with_default_texts():
    out = execute_tool("get_qr_design_options", {}, None)
    url = out["frames"]["values"]["url"]
    assert url["ids"] == "1–11" and url["default_texts"]["2"] == "Scan Me" and 5 in url["no_text"]


def test_switching_frame_drops_the_old_frames_text(monkeypatch):
    old = json.loads(build_pattern_info(frame_id=1, frame_category="url"))
    monkeypatch.setattr(dispatcher, "retrieve_qr_code", lambda qrid, api_key: {"pattern_info": json.dumps(old), "info": "{}"})
    pi, _, err = dispatcher._merged_design({"qrid": "Qa", "frame_id": 2}, "k")
    assert err is None and pi["frame"]["textConfig"]["text"] == "Scan Me"


def test_set_qr_design_reports_the_saved_design(monkeypatch):
    saved = json.loads(build_pattern_info(frame_id=4, frame_category="url"))  # the code ended up with frame 4
    monkeypatch.setattr(dispatcher, "retrieve_qr_code", lambda qrid, api_key: {"pattern_info": json.dumps(saved), "info": "{}"})
    monkeypatch.setattr(dispatcher, "apply_design", lambda qrid, pi, api_key: {"qrid": qrid})
    monkeypatch.setattr(dispatcher, "_design_report", lambda *a, **k: {"summary": {"safe": True}, "scan": {}, "checks": []})
    out = dispatcher._set_qr_design_handler({"qrid": "Qa", "frame_id": 2, "frame_text": "Scan me"}, "k")
    assert out["saved_design"]["frame"]["id"] == 4
    assert any("frame" in d for d in out["not_applied"])


def test_set_qr_design_failure_says_why(monkeypatch):
    monkeypatch.setattr(dispatcher, "retrieve_qr_code", lambda qrid, api_key: {"pattern_info": None, "info": "{}"})
    monkeypatch.setattr(dispatcher, "apply_design", lambda qrid, pi, api_key: {"error": {"pattern_info": ["bad key"]}, "status_code": 400})
    monkeypatch.setattr(dispatcher, "_design_report", lambda *a, **k: {"summary": {"safe": True}, "scan": {}, "checks": []})
    out = dispatcher._set_qr_design_handler({"qrid": "Qa", "start_color": "#000000"}, "k")
    assert out["message"] == "The design wasn't saved: pattern_info: bad key"


# ── create_qr_code (A9, E2, F4/F5, A5/A6) ─────────────────────────────────── #

def test_create_builds_the_design_and_reports_what_was_saved(monkeypatch):
    sent = {}
    monkeypatch.setattr(dispatcher, "create_qr_code", lambda params, api_key: sent.update(params) or {"qrid": "Q1"})
    saved_pi = json.loads(build_pattern_info(start_color="#112233", frame_id=2, frame_category="url"))
    monkeypatch.setattr(dispatcher, "retrieve_qr_code", lambda qrid, api_key: {
        "qrid": "Q1", "qr_type": "dy", "tags_list": ["menu"], "pattern_info": json.dumps(saved_pi),
        "dynamic_url_object": {"complete_url": "https://scnv.io/abc", "url_hash": "abc"},
    })
    params = {"name": "Menu", "category": 1, "qr_type": "st", "tags": "menu,summer",
              "info": {"type": "url", "data": {"url": "https://example.com"}},
              "design": {"start_color": "#112233", "frame_id": 2}}
    out = dispatcher._create_qr_code_handler({"params": params}, "k")
    pi = sent["pattern_info"]
    assert pi["dataInfo"]["startColor"] == "#112233" and pi["frame"]["id"] == 2 and "design" not in sent
    assert out["saved"]["qr_type_label"] == "Dynamic" and out["saved"]["short_url"] == "https://scnv.io/abc"
    assert "mode: asked st, saved dy" in out["not_applied"] and "tags not saved: summer" in out["not_applied"]


def test_create_refuses_a_broken_link_without_rewriting_it(monkeypatch):
    monkeypatch.setattr(dispatcher, "create_qr_code", lambda *a, **k: pytest.fail("must not create"))
    info = {"type": "url", "data": {"url": "htps//www.example .com/sale"}}
    out = dispatcher._create_qr_code_handler({"params": {"category": 1, "qr_type": "dy", "info": info}}, "k")
    assert out["url_problem"]["original"] == "htps//www.example .com/sale"
    assert out["url_problem"]["suggested"] == "https://www.example.com/sale"


def test_create_failure_carries_the_backend_reason(monkeypatch):
    monkeypatch.setattr(dispatcher, "create_qr_code", lambda params, api_key: {"error": {"name": ["This field is required."]}, "status_code": 400})
    out = dispatcher._create_qr_code_handler({"params": {"category": 1, "qr_type": "dy", "info": "{}"}}, "k")
    assert out["message"] == "The QR code wasn't created: name: This field is required."


def test_create_refuses_a_bad_logo_before_saving(monkeypatch):
    monkeypatch.setattr(dispatcher, "create_qr_code", lambda *a, **k: pytest.fail("must not create"))
    out = dispatcher._create_qr_code_handler(
        {"params": {"category": 1, "qr_type": "dy", "info": "{}", "design": {"logo_url": "https://x.io/a.webp"}}}, "k")
    assert "logo_url" in out["error"]


def test_app_rules_win_over_the_category_row(monkeypatch):
    rows = {"All": [{"id": 30, "name": "App Deep Link", "slug": "appDeepLink", "allowed_qr_types": "bt"}]}
    qr_categories._cache.clear()
    monkeypatch.setattr(qr_categories, "_fetch", lambda api_key: rows)
    monkeypatch.setattr(dispatcher, "create_qr_code", lambda *a, **k: pytest.fail("must not create"))
    out = dispatcher._create_qr_code_handler({"params": {"category": 30, "qr_type": "st", "info": "{}"}}, "k")
    assert "only be Dynamic" in out["message"]
    listed = qr_categories.with_app_qr_types(rows)
    assert listed["All"][0]["allowed_qr_types"] == "dy" and listed["All"][0]["allowed_modes"] == "Dynamic only"


def test_validate_qr_info_checks_mode_and_link(monkeypatch):
    monkeypatch.setattr(dispatcher, "validate_qr_info", lambda **k: pytest.fail("must not call the API"))
    out = dispatcher._validate_qr_info_handler({"category": "sms", "qr_type": "dy", "info": "{}"}, "k")
    assert out["valid"] is False and "Static" in out["message"]
    info = json.dumps({"type": "url", "data": {"url": "https//example.com"}})
    out = dispatcher._validate_qr_info_handler({"category": 1, "info": info}, "k")
    assert out["url_problem"]["suggested"] == "https://example.com"


def test_url_problem():
    assert url_problem("https://example.com/a?b=1") is None
    assert url_problem("example.com")["suggested"] == "https://example.com"
    assert url_problem("https://exa mple")["suggested"] is None
    assert info_url_problem({"type": "sms", "data": {"url": "x"}}) is None


# ── short link (A: change url hash) ───────────────────────────────────────── #

def test_update_short_link_uses_the_url_hash_endpoint_and_warns(api, monkeypatch):
    monkeypatch.setattr(dispatcher, "retrieve_qr_code", lambda qrid, api_key: {"dynamic_url_object": {"complete_url": "https://scnv.io/old"}})
    api.answers["qr/Qa/url-hash/"] = {"url_hash": "spring", "complete_url": "https://scnv.io/spring", "warning": "Reprint them."}
    out = execute_tool("update_qr_code", {"qrid": "Qa", "params": {"url_hash": "spring"}}, KEY)
    assert api.calls[-1]["method"] == "PATCH" and api.calls[-1]["body"] == {"url_hash": "spring"}
    assert out["short_link"] == {"url_hash": "spring", "short_url": "https://scnv.io/spring",
                                 "old_short_url": "https://scnv.io/old", "warning": "Reprint them."}


def test_taken_short_link_says_so(api, monkeypatch):
    monkeypatch.setattr(dispatcher, "retrieve_qr_code", lambda qrid, api_key: {"dynamic_url_object": {"url_hash": "old"}})
    api.answers["qr/Qa/url-hash/"] = _Resp(409, {"url_hash": ["This URL is already taken."]})
    out = execute_tool("update_qr_code", {"qrid": "Qa", "params": {"url_hash": "taken"}}, KEY)
    assert out["message"] == "The short link wasn't changed: url_hash: This URL is already taken."


@pytest.mark.parametrize("qrid", ["../users", "Qa/url-hash", "Qa?x=1", "Q a", "x" * 65])
def test_bad_qrid_is_refused_before_any_call(api, monkeypatch, qrid):
    monkeypatch.setattr(dispatcher, "retrieve_qr_code", lambda *a, **k: pytest.fail("must not read"))
    monkeypatch.setattr(dispatcher, "update_qr_code", lambda *a, **k: pytest.fail("must not update"))
    out = execute_tool("update_qr_code", {"qrid": qrid, "params": {"url_hash": "spring"}}, KEY)
    assert out["error"] == {"qrid": ["Not a valid id."]} and api.calls == []


def test_failed_read_means_no_patch(api, monkeypatch):
    monkeypatch.setattr(dispatcher, "retrieve_qr_code", lambda qrid, api_key: {"error": {"detail": "Not found."}, "status_code": 404})
    out = execute_tool("update_qr_code", {"qrid": "Qa", "params": {"url_hash": "spring"}}, KEY)
    assert api.calls == [] and "couldn't be read" in out["message"] and out["status_code"] == 404


def test_read_back_skips_an_unsafe_qrid(monkeypatch):
    monkeypatch.setattr(dispatcher, "retrieve_qr_code", lambda *a, **k: pytest.fail("must not read"))
    assert dispatcher._saved_design("../x", "k") is None
    assert dispatcher._created_outcome({"qrid": "a/b"}, {}, "k")["saved"]["qr_type"] is None


def test_duplicate_refuses_a_bad_qrid(api):
    assert execute_tool("duplicate_qr_code", {"qrid": "../qr"}, KEY)["error"] == {"qrid": ["Not a valid id."]}
    assert api.calls == []


def test_static_code_has_no_short_link(api, monkeypatch):
    monkeypatch.setattr(dispatcher, "retrieve_qr_code", lambda qrid, api_key: {"qrid": "Qa", "dynamic_url_object": None})
    out = execute_tool("update_qr_code", {"qrid": "Qa", "params": {"url_hash": "spring"}}, KEY)
    assert "Static" in out["error"]["url_hash"][0] and api.calls == []


# ── duplicate (A: duplicate) ──────────────────────────────────────────────── #

def test_duplicate_copies_like_the_app(api):
    api.answers["qr/Qa/"] = {"qrid": "Qa", "name": "Menu", "qr_type": "dy", "tags_list": ["x"],
                             "dynamic_url_object": {"custom_domain": None, "is_password_protected": True}}
    api.answers["qr/multi/"] = _Resp(201, [{"qrid": "Qb", "name": "Menu 2", "qr_type": "dy", "tags_list": [],
                                            "dynamic_url_object": {"complete_url": "https://scnv.io/new"}}])
    out = execute_tool("duplicate_qr_code", {"qrid": "Qa", "name": "Menu 2"}, KEY)
    body = api.calls[1]["body"]
    assert body["name"] == "Menu 2" and body["number_of_copies"] == 1 and body["qrid"] == "Qa"
    assert body["pattern_info"] is True and body["tags"] is False and body["password"] is True and body["is_copy"] is True
    assert (out["qrid"], out["name"], out["short_url"]) == ("Qb", "Menu 2", "https://scnv.io/new")


def test_duplicate_failure_is_returned(api):
    api.answers["qr/Qa/"] = {"qrid": "Qa", "name": "Menu", "qr_type": "st"}
    api.answers["qr/multi/"] = _Resp(400, {"name": ["Too long"]})
    assert "error" in execute_tool("duplicate_qr_code", {"qrid": "Qa"}, KEY)


# ── payments and plans (S22, B12/S1, A1–A4) ───────────────────────────────── #

def test_payments_show_the_amount_paid(api):
    api.answers["payment/"] = {"count": 1, "results": [{
        "id": 9, "amount": "0.00", "currency": "INR", "sale_date": "2026-12-01", "completed": True,
        "order": {"amount": "500.00", "plan": {"name": "Pro"}, "pricing": {"name": "Monthly"}},
    }]}
    row = execute_tool("list_payments", {}, KEY)["results"][0]
    assert (row["amount_paid"], row["currency"], row["plan"]) == ("0.00", "INR", "Pro")
    assert "500.00" not in json.dumps(row)


def test_available_plans_carry_live_prices(api):
    api.answers["plans/available/"] = _Resp(body=[{"id": 3, "name": "Pro", "quotas": [
        {"codename": "SHARED_USERS", "name": "Users", "value": 50}, {"codename": "SHARED_USERS", "name": "Users", "value": 20}]}])
    api.answers["plans/3/pricing/"] = {"pricing": [{"pricing": {"name": "Yearly", "period": 365}, "price": "99.00"}]}
    plan = execute_tool("list_available_plans", {}, KEY)["plans"][0]
    assert plan["prices"] == [{"period": "Yearly", "days": 365, "price": "99.00"}]
    assert plan["features"] == [{"name": "Users", "included": True, "limit": 50}]


def test_current_plan_limits_by_name(monkeypatch):
    plan = {"is_active": True, "plan": {"name": "Pro", "quotas": [
        {"codename": "SHARED_USERS", "name": "Users", "value": 50}, {"codename": "SHARED_USERS", "value": 20},
        {"codename": "CUSTOM_DOMAIN", "value": 1}, {"codename": "MANAGEMENT_API", "value": 0},
        {"codename": "AI_QR_TOKENS", "value": 10}, {"codename": "QR_ANALYTICS_ADVANCED", "value": 1, "is_boolean": True},
    ]}}
    monkeypatch.setattr(billing.requests, "get", lambda url, headers=None: _Resp(body=plan))

    def fake(method, path, api_key, params=None):
        return {
            "auth/stats/": {"shared_user_count": 3, "custom_domain_count": 1},
            "ai-assistance/token-usage/": {"token_used": 4},
            "plans/quota-topups/": {"results": [{"quota_codename": "AI_QR_TOKENS", "remaining": 5, "expires_at": "2999-01-01T00:00:00Z"},
                                                {"quota_codename": "AI_QR_TOKENS", "remaining": 7, "expires_at": "2000-01-01T00:00:00Z"}]},
        }.get(path, {"error": "x", "status_code": 500})

    monkeypatch.setattr(billing, "scanova", fake)
    out = billing.get_current_plan(api_key="k")
    limits = {e["name"]: e for e in out["limits"]}
    assert limits["Users (team members)"]["limit"] == 50 and limits["Users (team members)"]["remaining"] == 47
    assert limits["Custom domains"]["status"] == "used_up"
    assert limits["API keys"]["status"] == "not_on_plan"
    ai = limits["AI Studio credits (AI landing pages, per month)"]
    assert (ai["limit"], ai["extra_from_topups"], ai["remaining"]) == (15, 5, 11)
    assert out["analytics_level"] == "Advanced Analytics"
    # Raw codes only as the machine key `code`, never in a text field.
    assert "quotas" not in out["plan"]
    text = json.dumps([{k: v for k, v in e.items() if k != "code"} for e in out["limits"]])
    assert "SHARED_USERS" not in text


def test_ai_quota_tells_locked_from_used_up(monkeypatch):
    import mcp_http.ai_page_tools as ai

    monkeypatch.setattr(ai, "scanova", lambda m, p, k, **kw: {"plan": {"quotas": []}})
    assert ai.get_ai_page_quota({}, "k")["status"] == "not_on_plan"


# ── downloads (A23, large files) ──────────────────────────────────────────── #

def test_svg_for_print_keeps_format_and_colours(monkeypatch):
    seen = {}

    def get(url, headers=None, params=None):
        seen.update(params)
        return _Resp(content=b"<svg/>", headers={"content-type": "image/svg+xml"})

    monkeypatch.setattr(qrcode.requests, "get", get)
    out = qrcode.download_qr_code("Qa", {"file": "svg", "for_print": True}, api_key="k")
    assert "for_print" not in seen and seen["file"] == "svg" and "SVG" in out["format_note"]


def test_large_file_comes_with_a_link(monkeypatch):
    monkeypatch.setattr(qrcode.requests, "get", lambda url, headers=None, params=None: _Resp(
        content=b"x" * (qrcode.MAX_INLINE_BYTES + 1), headers={"content-type": "image/png"}))
    out = qrcode.download_qr_code("Qa", {"file": "png", "size": 2400}, api_key="k")
    assert out["download_page_url"].endswith("/qr/Qa") and "data_base64" not in out


# ── create_folder with qr_code_ids (A11/M5) ───────────────────────────────── #

def test_create_folder_moves_codes_in(monkeypatch):
    monkeypatch.setattr(dispatcher, "create_folder", lambda name, folder_type, api_key: {"id": 7, "name": name})
    moves = []
    monkeypatch.setattr(dispatcher, "move_qr_codes_to_folder",
                        lambda folder_id, qr_code_ids, api_key, from_folder_id=None: moves.append(qr_code_ids) or {"ok": True})
    out = execute_tool("create_folder", {"name": "Scova Test", "folder_type": "qr", "qr_code_ids": ["Qa", "Qb"]}, KEY)
    assert out["folder"] == {"id": 7, "name": "Scova Test"} and out["moved"] == ["Qa", "Qb"] and out["failed"] == []
    assert moves == [["Qa", "Qb"]]


def test_create_folder_reports_codes_that_did_not_move(monkeypatch):
    monkeypatch.setattr(dispatcher, "create_folder", lambda name, folder_type, api_key: {"id": 7, "name": name})

    def move(folder_id, qr_code_ids, api_key, from_folder_id=None):
        if "Qbad" in qr_code_ids:
            return {"error": {"detail": "QR code Qbad not found."}, "status_code": 404}
        return {"ok": True}

    monkeypatch.setattr(dispatcher, "move_qr_codes_to_folder", move)
    out = execute_tool("create_folder", {"name": "F", "folder_type": "qr", "qr_code_ids": ["Qa", "Qbad"]}, KEY)
    assert out["moved"] == ["Qa"] and out["failed"] == [{"qrid": "Qbad", "reason": "QR code Qbad not found."}]


def test_create_folder_without_codes_is_unchanged(monkeypatch):
    monkeypatch.setattr(dispatcher, "create_folder", lambda name, folder_type, api_key: {"id": 7, "name": name})
    assert execute_tool("create_folder", {"name": "F", "folder_type": "qr"}, KEY) == {"id": 7, "name": "F"}


def test_design_summary_reads_a_saved_design():
    pi = build_pattern_info(start_color="#123456", frame_id=3, frame_category="url", logo_url="https://x.io/a.png")
    s = design_summary(pi)
    assert s["color"] == "#123456" and s["frame"]["id"] == 3 and s["frame"]["text"] == "Our Website" and s["logo"] == "https://x.io/a.png"

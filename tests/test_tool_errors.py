"""Tool errors an assistant can act on (QCG-21110).

In 30 days 41 calls from Trycon AI's Scanova assistant failed: get_qr_analytics and top_qr_codes_by_scans were asked
for 2000-01-01 → today, past qcg-backend's analytics limits (730 days, 200 QR codes), and the API answered 400 "High
Volume of data…". The tools now state those limits; a missing period defaults to the last 30 days, while a given
one goes to the API unchanged. Errors this server finds itself name their field in the API's own (DRF) shape, a
page past the end of a list is an empty page, and add_user sends what the API requires.
"""

import json
from datetime import date, timedelta

import pytest

import analytics
import scanova_api
import users
from mcp_http.dispatcher import _analytics_period, execute_tool
from mcp_http.normalizer import normalize
from mcp_http.registry import list_mcp_tools

KEY = "key123"
REQUIRED = ["This field is required."]


class _Resp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body
        self.text = json.dumps(body)

    def json(self):
        return self._body


def _tool(name):
    return next(t for t in list_mcp_tools() if t["name"] == name)


# ── 1. analytics periods ──────────────────────────────────────────────────── #

ANALYTICS_DATES = {
    "get_qr_analytics": ("from_date", "to_date"),
    "get_account_scan_breakdown": ("from_date", "to_date"),
    "top_qr_codes_by_scans": ("from_date", "to_date"),
    "create_analytics_report": ("start_date", "end_date"),
}


@pytest.mark.parametrize("name", sorted(ANALYTICS_DATES))
def test_analytics_tools_state_the_limits_and_type_their_dates(name):
    tool = _tool(name)
    text = tool["description"] + json.dumps(tool["inputSchema"])
    assert "730 days" in text and "last 30 days" in text and "YYYY-MM-DD" in text
    assert "not after" in text
    for field in ANALYTICS_DATES[name]:
        assert tool["inputSchema"]["properties"][field]["format"] == "date", (name, field)


@pytest.mark.parametrize("name", ["get_qr_analytics", "get_account_scan_breakdown"])
def test_qr_analytics_name_the_200_code_cap_and_the_report_for_more(name):
    tool = _tool(name)
    assert "200 QR codes" in tool["description"] and "create_analytics_report" in tool["description"]


def test_get_qr_analytics_q_is_capped_at_200():
    assert _tool("get_qr_analytics")["inputSchema"]["properties"]["q"]["maxItems"] == 200


@pytest.fixture
def post(monkeypatch):
    calls = []

    def fake(url, headers=None, params=None, json=None, **kw):
        calls.append({"url": url, "params": params, "body": json})
        return _Resp(200, {"count": 3})

    monkeypatch.setattr(analytics.requests, "post", fake)
    monkeypatch.setattr(users.requests, "post", fake)
    return calls


def test_a_missing_period_is_the_last_30_days(post):
    today = date.today()
    execute_tool("get_qr_analytics", {"filter_by": "qrid", "q": ["Qa"], "types": ["count"]}, KEY)
    execute_tool("get_account_scan_breakdown", {"types": ["count"]}, KEY)
    for call in post:
        assert call["params"]["to"] == today.isoformat()
        assert call["params"]["from"] == (today - timedelta(days=29)).isoformat()


def test_a_given_period_is_sent_unchanged_even_past_the_limit(post):
    # Never clamped here: the API's own message about the period comes back to the assistant.
    execute_tool("get_qr_analytics", {"filter_by": "qrid", "q": ["Qa"], "types": ["count"], "from_date": "2000-01-01", "to_date": "2026-12-10"}, KEY)
    execute_tool("get_account_scan_breakdown", {"types": ["count"], "from_date": "2026-12-10", "to_date": "2026-01-01"}, KEY)
    assert [(c["params"]["from"], c["params"]["to"]) for c in post] == [("2000-01-01", "2026-12-10"), ("2026-12-10", "2026-01-01")]


def test_one_missing_end_is_filled_from_the_other():
    today = date(2026, 12, 10)
    assert _analytics_period({"to_date": "2026-06-30"}, today) == {"from_date": "2026-06-01", "to_date": "2026-06-30"}
    assert _analytics_period({"from_date": "2026-01-01"}, today) == {"from_date": "2026-01-01", "to_date": "2026-12-10"}


def test_analytics_without_its_other_inputs_names_them(post):
    out = execute_tool("get_qr_analytics", {"types": ["count"]}, KEY)
    assert out["error"] == {"filter_by": REQUIRED, "q": REQUIRED}
    assert post == []


# ── 2. field-named errors ─────────────────────────────────────────────────── #

def test_a_field_error_keeps_the_envelope_and_names_the_field():
    env = normalize(execute_tool("set_qr_design", {}, KEY), "set_qr_design")
    assert env["ok"] is False and env["status_code"] == 400
    assert env["error"] == {"qrid": REQUIRED}
    assert env["raw"] == {"error": {"qrid": REQUIRED}, "status_code": 400}
    assert set(env) == {"ok", "status_code", "endpoint", "request_id", "data", "pagination", "error", "raw"}


def test_an_invalid_id_names_its_field():
    env = normalize(execute_tool("list_form_responses", {"form_id": "../x"}, KEY), "list_form_responses")
    assert env["status_code"] == 400 and env["error"] == {"form_id": ["Not a valid id."]}


def test_a_bad_days_value_names_days():
    env = normalize(execute_tool("top_qr_codes_by_scans", {"days": 0}, KEY), "top_qr_codes_by_scans")
    assert env["status_code"] == 400 and list(env["error"]) == ["days"]


# ── 3. a page past the end ────────────────────────────────────────────────── #

def test_a_page_past_the_end_is_an_empty_page(monkeypatch):
    monkeypatch.setattr(scanova_api.requests, "request", lambda *a, **k: _Resp(404, {"detail": "Invalid page."}))
    env = normalize(execute_tool("list_analytics_reports", {"page": 99}, KEY), "list_analytics_reports")
    assert env["ok"] is True and env["status_code"] == 200 and env["error"] is None
    assert env["data"] == [] and env["pagination"]["next"] is None


def test_any_other_404_is_still_an_error(monkeypatch):
    monkeypatch.setattr(scanova_api.requests, "request", lambda *a, **k: _Resp(404, {"detail": "Not found."}))
    env = normalize(execute_tool("get_custom_domain", {"domain_id": "4"}, KEY), "get_custom_domain")
    assert env["ok"] is False and env["status_code"] == 404
    # Only the list tools (those taking a page) read "Invalid page." as the end of the list.
    paged_elsewhere = normalize({"error": {"detail": "Invalid page."}, "status_code": 404}, "get_custom_domain")
    assert paged_elsewhere["ok"] is False


# ── 4. add_user ───────────────────────────────────────────────────────────── #

def test_add_user_sends_name_and_the_roles_id(post):
    execute_tool("add_user", {"email": "a@b.co", "name": "Asha", "access_level": 7}, KEY)
    (call,) = post
    assert call["url"].endswith("/multi-users/")
    assert call["body"] == {"email": "a@b.co", "name": "Asha", "access_level": 7}


def test_add_user_schema_matches_the_api():
    tool = _tool("add_user")
    schema = tool["inputSchema"]
    assert set(schema["required"]) == {"email", "name", "access_level"}
    assert "role" not in schema["properties"]
    assert schema["properties"]["name"]["maxLength"] == 20
    assert "list_user_roles" in tool["description"] and "list_user_roles" in schema["properties"]["access_level"]["description"]


def test_add_user_validation_names_the_fields(post):
    assert execute_tool("add_user", {"email": "a@b.co"}, KEY)["error"] == {"name": REQUIRED, "access_level": REQUIRED}
    assert list(execute_tool("add_user", {"email": "a@b.co", "name": "x" * 21, "access_level": 7}, KEY)["error"]) == ["name"]
    assert post == []

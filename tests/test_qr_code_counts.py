"""One rule for "how many QR codes" (F5): the app's QR Codes list count, drafts included, with `drafts` beside it.

get_account_stats, list_qr_codes and get_analytics_overview used to disagree (16 vs 17 vs 22) because auth/stats
leaves drafts out, the list keeps them, and the overview counts dynamic codes only.
"""
import json

import pytest

import scanova_api
from analytics import QR_COUNT_RULE
from mcp_http.dispatcher import execute_tool
from mcp_http.registry import list_mcp_tools

KEY = "key123"


class _Resp:
    def __init__(self, body):
        self.status_code = 200
        self._body = body
        self.text = json.dumps(body)

    def json(self):
        return self._body


@pytest.fixture
def api(monkeypatch):
    """The fake account: 22 codes in the list, 6 of them drafts; auth/stats' quota count is 16."""
    calls = []

    def answer(path, params):
        params = params or {}
        if path == "qr/":
            if params.get("status") == "draft":
                return {"count": 2 if params.get("search") else 6, "results": []}
            return {"count": 5 if params.get("search") else 22, "next": None, "previous": None, "results": []}
        if path == "auth/stats/":
            return {"total_qr_count": 16, "dynamic_qr_count": 10, "static_qr_count": 6}
        if path == "analytics/overview/":
            return {"all_time": {"count_total_qr_codes": 19, "count_total_scans": 40}}
        raise AssertionError(path)

    def request(method, url, headers=None, params=None, json=None, timeout=None):
        path = url.split("/", 3)[-1]
        calls.append((method, path, params or {}))
        return _Resp(answer(path, params))

    def get(url, headers=None, params=None, **kw):
        return request("GET", url, headers=headers, params=params)

    monkeypatch.setattr(scanova_api.requests, "request", request)
    monkeypatch.setattr(scanova_api.requests, "get", get)
    return calls


def test_account_stats_carry_the_list_count_and_drafts(api):
    out = execute_tool("get_account_stats", {}, KEY)
    assert out["total_qr_count"] == 16  # the quota count, unchanged
    assert out["qr_code_counts"] == {"qr_codes": 22, "drafts": 6, "published": 16}


def test_list_count_includes_drafts_and_says_how_many(api):
    out = execute_tool("list_qr_codes", {}, KEY)
    assert (out["count"], out["drafts"], out["published"]) == (22, 6, 16)


def test_list_drafts_follow_the_same_filters(api):
    out = execute_tool("list_qr_codes", {"search": "menu", "page": 2, "limit": 5}, KEY)
    assert (out["count"], out["drafts"]) == (5, 2)
    draft_call = [c for c in api if c[2].get("status") == "draft"][-1]
    assert draft_call[2] == {"search": "menu", "status": "draft", "page_size": 1}


def test_overview_total_is_the_list_count(api):
    out = execute_tool("get_analytics_overview", {"sections": ["all_time"]}, KEY)
    assert out["all_time"]["count_total_qr_codes"] == 22
    assert out["all_time"]["count_dynamic_qr_codes"] == 19
    assert out["qr_code_counts"] == {"qr_codes": 22, "drafts": 6, "published": 16}


def test_all_three_tools_agree(api):
    stats = execute_tool("get_account_stats", {}, KEY)["qr_code_counts"]["qr_codes"]
    listed = execute_tool("list_qr_codes", {}, KEY)["count"]
    overview = execute_tool("get_analytics_overview", {}, KEY)["all_time"]["count_total_qr_codes"]
    assert stats == listed == overview == 22


def test_the_rule_is_in_every_counting_tool_description():
    tools = {t["name"]: t["description"] for t in list_mcp_tools()}
    for name in ("get_account_stats", "list_qr_codes", "get_analytics_overview"):
        assert QR_COUNT_RULE in tools[name], name

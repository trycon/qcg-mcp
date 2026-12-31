"""Quota value semantics (Anuj, QCG-21110): boolean 1 or -1 = available, 0 = not available; number -1 = unlimited,
0 = not available, N > 0 = the limit. POWERED_BY_SCANOVA 1/-1 = white-labelled (no badge), 0/missing = badge shows."""

import pytest

import billing
from mcp_http import ai_page_tools


@pytest.mark.parametrize("value,status", [(1, "included"), (-1, "included"), (0, "not_on_plan")])
def test_boolean_values(value, status):
    assert billing.limit_entry("White label", {"value": value, "is_boolean": True}, None)["status"] == status


@pytest.mark.parametrize("value,used,status,remaining", [
    (-1, 7, "unlimited", None),
    (0, 0, "not_on_plan", 0),
    (500, None, "available", None),  # e.g. BULK_OPERATION: up to 500 rows per operation
    (5, 3, "available", 2),
    (5, 5, "used_up", 0),
])
def test_number_values(value, used, status, remaining):
    entry = billing.limit_entry("Users", {"value": value}, used)
    assert (entry["status"], entry["remaining"]) == (status, remaining)


def test_missing_quota_is_not_on_plan():
    assert billing.limit_entry("Users", None, None)["status"] == "not_on_plan"


@pytest.mark.parametrize("value,white_label", [(1, True), (-1, True), (0, False), (None, False)])
def test_powered_by_scanova(value, white_label):
    row = None if value is None else {"value": value, "is_boolean": True}
    entry = billing.described("POWERED_BY_SCANOVA", row, billing.limit_entry("White label", row, None))
    assert (entry["status"] == "included") is white_label
    if not white_label:
        assert "Powered by Scanova" in entry["when_missing"]


def test_analytics_level_counts_minus_one_as_on():
    assert billing.analytics_level({"QR_ANALYTICS_ADVANCED": {"value": -1}}) == "Advanced Analytics"
    assert billing.analytics_level({"QR_ANALYTICS_ADVANCED": {"value": 0}, "QR_ANALYTICS_OVERVIEW": {"value": 1}}) == "Basic Analytics"


@pytest.mark.parametrize("value,status", [(-1, "unlimited"), (0, "not_on_plan"), (None, "not_on_plan")])
def test_ai_page_quota_values(monkeypatch, value, status):
    quotas = [] if value is None else [{"codename": "AI_QR_TOKENS", "value": value}]
    monkeypatch.setattr(ai_page_tools, "scanova", lambda m, p, k, **kw: {"plan": {"quotas": quotas}})
    assert ai_page_tools.get_ai_page_quota({}, "k")["status"] == status


@pytest.mark.parametrize("used,status", [(3, "available"), (10, "used_up")])
def test_ai_page_quota_number(monkeypatch, used, status):
    answers = {"plans/current/": {"plan": {"quotas": [{"codename": "AI_QR_TOKENS", "value": 10}]}},
               "ai-assistance/token-usage/": {"token_used": used}, "plans/quota-topups/": []}
    monkeypatch.setattr(ai_page_tools, "scanova", lambda m, p, k, **kw: answers[p])
    assert ai_page_tools.get_ai_page_quota({}, "k")["status"] == status

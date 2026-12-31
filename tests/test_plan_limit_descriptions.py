"""get_current_plan.limits[]: every limit carries code (machine key), name, description (Scanova's Quota.description,
passed through), when_missing, limit, used, remaining and status; white label, advanced analytics, bulk batch size and
SSO are named (QCG-21110)."""

import json
import re

import billing

LIMIT_KEYS = {"code", "name", "description", "when_missing", "status", "status_text", "limit", "used", "remaining"}


class _Resp:
    status_code = 200

    def __init__(self, body):
        self._body = body
        self.text = json.dumps(body)

    def json(self):
        return self._body


def _plan(monkeypatch, quotas, stats=None):
    monkeypatch.setattr(billing.requests, "get", lambda url, headers=None: _Resp({"is_active": True, "plan": {"name": "Pro", "quotas": quotas}}))
    monkeypatch.setattr(billing, "scanova", lambda m, p, k, params=None: (stats or {}) if p == "auth/stats/" else {"count": 0})
    return billing.get_current_plan(api_key="k")


def test_every_limit_has_the_full_shape_and_passes_descriptions_through(monkeypatch):
    out = _plan(monkeypatch, [
        {"codename": "SHARED_USERS", "name": "Users", "value": 5, "description": "Team members you can add."},
        {"codename": "BULK_OPERATION", "value": 500},
        {"codename": "POWERED_BY_SCANOVA", "value": 1, "is_boolean": True, "description": "White label."},
    ], stats={"shared_user_count": 5})
    limits = {e["code"]: e for e in out["limits"]}
    for e in out["limits"]:
        assert LIMIT_KEYS <= set(e), e
    users = limits["SHARED_USERS"]
    assert (users["description"], users["status"], users["limit"], users["used"], users["remaining"]) == (
        "Team members you can add.", "used_up", 5, 5, 0)
    assert limits["BULK_OPERATION"]["name"] == "Bulk operation batch size (QR codes per operation)"
    assert limits["BULK_OPERATION"]["description"] == "" and limits["BULK_OPERATION"]["limit"] == 500
    assert limits["POWERED_BY_SCANOVA"]["status"] == "included"


def test_missing_features_say_what_to_suggest(monkeypatch):
    out = _plan(monkeypatch, [{"codename": "TOTAL_QR_CODES", "value": 10}])
    limits = {e["code"]: e for e in out["limits"]}
    advanced = limits["QR_ANALYTICS_ADVANCED"]
    assert advanced["status"] == "not_on_plan" and "730 days" in advanced["when_missing"] and "total scan counts" in advanced["when_missing"]
    assert limits["POWERED_BY_SCANOVA"]["status"] == "not_on_plan"
    assert limits["CUSTOM_DOMAIN"]["when_missing"].startswith("Not included")
    assert out["sso"]["status"] == "contact_sales" and "Enterprise" in out["sso"]["when_missing"]


def test_no_raw_code_in_any_text_field(monkeypatch):
    out = _plan(monkeypatch, [{"codename": "SHARED_USERS", "value": 5}, {"codename": "AI_QR_TOKENS", "value": 0}])
    for e in out["limits"]:
        for key, value in e.items():
            if key != "code" and isinstance(value, str):
                assert not re.search(r"\b[A-Z]+(_[A-Z]+)+\b", value), (key, value)

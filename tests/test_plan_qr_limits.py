"""get_current_plan sums up the QR code caps: TOTAL_QR_CODES and the per-type DYNAMIC/STATIC_QR_CODES (F82)."""

import billing


class _Resp:
    status_code = 200

    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


def _plan(*quotas):
    return {"is_active": True, "plan": {"name": "Pro", "quotas": [{"codename": c, "value": v} for c, v in quotas]}}


def test_per_type_and_total_limits_with_usage(monkeypatch):
    monkeypatch.setattr(billing.requests, "get", lambda url, headers=None: _Resp(
        _plan(("TOTAL_QR_CODES", -1), ("DYNAMIC_QR_CODES", 3), ("STATIC_QR_CODES", "10"), ("SCANS", 100))))
    seen = {}

    def stats(method, path, api_key, params=None):
        seen.update(path=path, params=params)
        # A restricted member: their own (scoped) counts differ from the account's; limits use the account's.
        return {"total_qr_count": 1, "dynamic_qr_count": 1, "static_qr_count": 0,
                "account_qr_count": 5, "account_dynamic_qr_count": 3, "account_static_qr_count": 2}

    monkeypatch.setattr(billing, "scanova", stats)
    out = billing.get_current_plan(api_key="k")
    limits = out["qr_code_limits"]
    # Readable names, never the raw codes (QCG-21110).
    assert limits["total"] == {"quota": "QR Codes (all types)", "limit": None, "unlimited": True, "used": 5, "remaining": None}
    assert limits["dynamic"] == {"quota": "Dynamic QR Codes", "limit": 3, "unlimited": False, "used": 3, "remaining": 0}
    assert limits["static"]["remaining"] == 8
    assert seen["path"] == "auth/stats/" and "account_dynamic_qr_count" in seen["params"]["fields"]
    assert "dynamic_qr_count" not in seen["params"]["fields"].split(",")
    assert "qr_code_limits_note" in out


def test_scoped_counts_alone_leave_usage_unknown(monkeypatch):
    # Without the account-wide counters, a member's scoped counts must not pass for the account's usage.
    monkeypatch.setattr(billing.requests, "get", lambda url, headers=None: _Resp(_plan(("TOTAL_QR_CODES", 50))))
    monkeypatch.setattr(billing, "scanova", lambda *a, **k: {"total_qr_count": 1})
    total = billing.get_current_plan(api_key="k")["qr_code_limits"]["total"]
    assert total["used"] is None and total["remaining"] is None


def test_usage_unknown_still_reports_limits(monkeypatch):
    monkeypatch.setattr(billing.requests, "get", lambda url, headers=None: _Resp(_plan(("TOTAL_QR_CODES", 50))))
    monkeypatch.setattr(billing, "scanova", lambda *a, **k: {"error": "nope", "status_code": 500})
    total = billing.get_current_plan(api_key="k")["qr_code_limits"]["total"]
    assert total["limit"] == 50 and total["used"] is None and total["remaining"] is None


def test_plan_without_qr_quotas_makes_no_stats_call(monkeypatch):
    monkeypatch.setattr(billing.requests, "get", lambda url, headers=None: _Resp(_plan(("SCANS", 100))))
    monkeypatch.setattr(billing, "scanova", lambda *a, **k: (_ for _ in ()).throw(AssertionError("not called")))
    assert "qr_code_limits" not in billing.get_current_plan(api_key="k")

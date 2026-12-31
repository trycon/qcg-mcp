"""create_qr_code checks the category and qr_type against the account's live categories (GET qr/category/,
QRCategory.allowed_qr_types) before calling the API (F56/F57)."""

import mcp_http.dispatcher as dispatcher
import qr_categories

CATEGORIES = {
    "All": [
        {"id": 1, "name": "Website URL", "slug": "url", "allowed_qr_types": "bt"},
        {"id": 5, "name": "SMS", "slug": "sms", "allowed_qr_types": "st"},
        {"id": 20, "name": "Event", "slug": "event", "allowed_qr_types": "dy"},
        {"id": 40, "name": "Calendar", "slug": "calendar", "allowed_qr_types": "st"},
        {"id": 50, "name": "Only Dynamic", "slug": "onlyDy", "allowed_qr_types": "dy"},
    ]
}


def _live(monkeypatch, answer=CATEGORIES):
    calls = []

    def fetch(api_key):
        calls.append(api_key)
        return answer

    monkeypatch.setattr(qr_categories, "_fetch", fetch)
    return calls


def _no_api(monkeypatch):
    def _unexpected(params, api_key):
        raise AssertionError("create_qr_code should not reach the API")

    monkeypatch.setattr(dispatcher, "create_qr_code", _unexpected)


def test_static_only_category_refuses_dynamic(monkeypatch):
    _live(monkeypatch)
    _no_api(monkeypatch)
    params = {"name": "Text me", "category": 5, "qr_type": "dy", "info": "{}"}
    r = dispatcher._create_qr_code_handler({"params": params}, api_key="k")
    msg = r["error"]["qr_type"][0]
    assert "SMS" in msg and "Static" in msg and '"st"' in msg
    assert r["status_code"] == 400 and r["attempted_params"] == params


def test_dynamic_only_category_refuses_static(monkeypatch):
    _live(monkeypatch)
    _no_api(monkeypatch)
    r = dispatcher._create_qr_code_handler({"params": {"category": 50, "qr_type": "st", "info": "{}"}}, api_key="k")
    assert "Dynamic" in r["error"]["qr_type"][0]


def test_both_allowed_passes_through(monkeypatch):
    _live(monkeypatch)
    sent = {}
    monkeypatch.setattr(dispatcher, "create_qr_code", lambda params, api_key: sent.update(params) or {"qrid": "Q1"})
    r = dispatcher._create_qr_code_handler({"params": {"category": 1, "qr_type": "st", "info": "{}"}}, api_key="k")
    # The answer also carries what was read back (saved); here the read-back is offline.
    assert r["qrid"] == "Q1" and sent["qr_type"] == "st"


def test_missing_qr_type_filled_when_only_one_allowed(monkeypatch):
    _live(monkeypatch)
    sent = {}
    monkeypatch.setattr(dispatcher, "create_qr_code", lambda params, api_key: sent.update(params) or {"qrid": "Q1"})
    dispatcher._create_qr_code_handler({"params": {"category": "5", "info": "{}"}}, api_key="k")
    assert sent["qr_type"] == "st" and sent["category"] == 5


def test_category_by_slug_or_name_becomes_id(monkeypatch):
    _live(monkeypatch)
    sent = []
    monkeypatch.setattr(dispatcher, "create_qr_code", lambda params, api_key: sent.append(params) or {"qrid": "Q1"})
    dispatcher._create_qr_code_handler({"params": {"category": "calendar", "qr_type": "st", "info": "{}"}}, api_key="k")
    dispatcher._create_qr_code_handler({"params": {"category": "Website URL", "qr_type": "dy", "info": "{}"}}, api_key="k")
    assert [p["category"] for p in sent] == [40, 1]


def test_unknown_category_name_is_refused(monkeypatch):
    _live(monkeypatch)
    _no_api(monkeypatch)
    r = dispatcher._create_qr_code_handler({"params": {"category": "hologram", "qr_type": "st"}}, api_key="k")
    assert "Unknown QR code category" in r["error"]["category"][0]


def test_page_category_by_name_points_to_create_page(monkeypatch):
    _live(monkeypatch)
    _no_api(monkeypatch)
    r = dispatcher._create_qr_code_handler({"params": {"category": "event", "qr_type": "dy"}}, api_key="k")
    assert r["use_tool"] == "create_page" and r["page_category"] == "event"


def test_static_name_known_offline_resolves(monkeypatch):
    """Without the live list a reference name still maps to its id; the type check is left to the API."""
    sent = {}
    monkeypatch.setattr(dispatcher, "create_qr_code", lambda params, api_key: sent.update(params) or {"qrid": "Q1"})
    dispatcher._create_qr_code_handler({"params": {"category": "sms", "qr_type": "dy", "info": "{}"}}, api_key="k")
    assert sent["category"] == 5 and sent["qr_type"] == "dy"


def test_categories_are_cached_per_key(monkeypatch):
    calls = _live(monkeypatch)
    monkeypatch.setattr(dispatcher, "create_qr_code", lambda params, api_key: {"qrid": "Q1"})
    for _ in range(3):
        dispatcher._create_qr_code_handler({"params": {"category": 1, "qr_type": "dy", "info": "{}"}}, api_key="k")
    dispatcher._create_qr_code_handler({"params": {"category": 1, "qr_type": "dy", "info": "{}"}}, api_key="other")
    assert calls == ["k", "other"]


def test_grouped_answer_is_flattened(monkeypatch):
    _live(monkeypatch, {"Favorites": [CATEGORIES["All"][1]], "Other QR Code Categories": CATEGORIES["All"]})
    rows = qr_categories.live_categories("k")
    assert sorted(r["id"] for r in rows) == [1, 5, 20, 40, 50]

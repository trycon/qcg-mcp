"""Calendar (F58): a static category whose id lives only in the account's category table, found by slug."""

import qr_categories
from qrcode import get_qr_category_fields

LIVE = {"All": [{"id": 37, "name": "Calendar", "slug": "calendar", "allowed_qr_types": "st"}]}


def test_calendar_by_slug_offline_has_shape_without_id():
    r = get_qr_category_fields("calendar")
    assert r["category"] == "calendar" and "id" not in r
    assert r["info_example"]["type"] == "calendar"
    assert {"name", "startDate"} <= set(r["info_example"]["data"])
    assert "Event page" in r["notes"]


def test_calendar_id_resolved_from_live_list(monkeypatch):
    monkeypatch.setattr(qr_categories, "_fetch", lambda api_key: LIVE)
    assert get_qr_category_fields("Calendar", api_key="k")["id"] == 37
    assert get_qr_category_fields(37, api_key="k")["slug"] == "calendar"
    assert get_qr_category_fields(api_key="k")["categories"]["calendar"]["id"] == 37


def test_listing_includes_calendar():
    assert "calendar" in get_qr_category_fields()["categories"]


def test_lookup_by_name_for_numbered_category():
    assert get_qr_category_fields("SMS")["category"] == 5


def test_create_with_calendar_offline_asks_for_the_id():
    params, err = qr_categories.prepare_create({"category": "calendar", "qr_type": "st"}, "k")
    assert "get_qr_categories" in err["error"]["category"][0]

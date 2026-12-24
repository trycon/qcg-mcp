"""QR code results carry readable labels beside the raw values (F20/F68)."""

from mcp_http.normalizer import normalize
from mcp_http.readable import human_date, readable_qr

ROW = {
    "qrid": "Qabc", "name": "Menu", "qr_type": "dy", "is_active": True, "is_currently_draft": False,
    "category": {"id": 1, "name": "Website URL", "slug": "url"},
    "created": "2026-12-24T08:35:00Z", "modified": "2026-12-24T14:05:00+05:30",
}


def test_labels_added_and_raw_values_kept():
    out = readable_qr(ROW)
    assert out["category_id"] == 1 and out["category_name"] == "Website URL"
    assert out["qr_type_label"] == "Dynamic" and out["status_label"] == "Active"
    assert out["created_display"] == "24 Dec 2026, 08:35 UTC"
    assert out["modified_display"] == "24 Dec 2026, 14:05 UTC+05:30"
    assert out["qr_type"] == "dy" and out["created"] == ROW["created"] and out["category"] == ROW["category"]


def test_category_id_only_uses_reference_name_and_draft_status():
    out = readable_qr({"qrid": "Q", "category": 5, "qr_type": "st", "is_active": True, "is_currently_draft": True})
    assert out["category_name"] == "SMS" and out["qr_type_label"] == "Static" and out["status_label"] == "Draft"


def test_non_qr_objects_untouched():
    assert readable_qr({"id": 3, "name": "Folder"}) == {"id": 3, "name": "Folder"}


def test_human_date_edge_cases():
    assert human_date("2027-01-15") == "15 Jan 2027"
    assert human_date("not a date") is None and human_date(None) is None


def test_list_and_retrieve_results_are_readable():
    listed = normalize({"count": 1, "next": None, "previous": None, "results": [ROW]}, "list_qr_codes")
    assert listed["data"]["results"][0]["category_name"] == "Website URL"
    single = normalize(ROW, "retrieve_qr_code")
    assert single["data"]["qr_type_label"] == "Dynamic"


def test_other_tools_untouched():
    out = normalize({"count": 1, "results": [ROW]}, "list_folders")
    assert "category_name" not in out["data"]["results"][0]

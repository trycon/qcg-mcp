# Page types sent to create_qr_code are redirected to create_page, not to the app.
from mcp_http.dispatcher import _create_qr_code_handler


def test_event_points_to_create_page():
    r = _create_qr_code_handler({"params": {"category": 20, "name": "Music night light"}}, api_key="k")
    assert r["use_tool"] == "create_page" and r["page_category"] == "event"
    assert "app.scanova.io" not in r["error"]


def test_non_page_type_still_needs_the_app():
    r = _create_qr_code_handler({"params": {"category": 19}}, api_key="k")
    assert "use_tool" not in r and "app.scanova.io" in r["error"]

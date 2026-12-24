from mcp_http.dispatcher import _list_qr_params


def test_limit_argument_maps_to_page_size_query_param():
    """The Scanova API's qr/ list endpoint uses page_size, not limit —
    https://docs.scanova.io/api-reference/management-api/qr/list"""
    params = _list_qr_params({"limit": 15})
    assert params == {"page_size": 15}
    assert "limit" not in params


def test_page_and_search_and_is_page_pass_through():
    params = _list_qr_params({"page": 2, "limit": 20, "search": "flyer", "is_page": False})
    assert params == {"page": 2, "page_size": 20, "search": "flyer", "is_page": False}


def test_limit_above_cap_is_clamped_to_twenty():
    """Enforced server-side (not just the input schema's "maximum") so a
    client that ignores the schema can't request more than one page's
    worth in a single call — it must paginate via "page" instead."""
    params = _list_qr_params({"limit": 100})
    assert params == {"page_size": 20}


def test_no_arguments_returns_none():
    assert _list_qr_params({}) is None


def test_type_status_category_folder_filters_map_to_the_api():
    """F5: qr_type is the API's `type` filter; status/category/folder pass through (qcg-backend QRCodeFilter)."""
    params = _list_qr_params({"qr_type": "st", "status": "active,inactive", "category": "vcard,sms", "folder": 7})
    assert params == {"type": "st", "status": "active,inactive", "category": "vcard,sms", "folder": 7}


def test_status_filter_skips_the_drafts_split(monkeypatch):
    import mcp_http.dispatcher as dispatcher

    monkeypatch.setattr(dispatcher, "list_qr_codes", lambda params, api_key: {"count": 3, "results": []})
    monkeypatch.setattr(dispatcher, "draft_count", lambda *a: (_ for _ in ()).throw(AssertionError("not called")))
    out = dispatcher._list_qr_codes_handler({"status": "active"}, api_key="k")
    assert out == {"count": 3, "results": []}


def test_activation_date_is_documented_for_create_and_update():
    from mcp_http.schemas import CREATE_QR_PARAMS_SCHEMA, UPDATE_QR_PARAMS_SCHEMA

    for schema in (CREATE_QR_PARAMS_SCHEMA, UPDATE_QR_PARAMS_SCHEMA):
        assert {"activate_on", "activate_on_timezone", "activate_on_text"} <= set(schema["properties"])

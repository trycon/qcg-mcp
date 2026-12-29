"""create_qr_code sets folder, tags and the custom slug (url_hash) at create (F60); tags go as the API's
comma-separated string."""

import qrcode
from mcp_http.schemas import CREATE_QR_PARAMS_SCHEMA


class _Resp:
    status_code = 201

    def json(self):
        return {"qrid": "Q1"}


def test_create_sends_folder_tags_and_slug(monkeypatch):
    sent = {}

    def post(url, headers=None, json=None):
        sent.update(json)
        return _Resp()

    monkeypatch.setattr(qrcode.requests, "post", post)
    params = {"name": "Menu", "category": 1, "qr_type": "dy", "info": {"type": "url", "data": {"url": "https://a.b"}},
              "folder": 12, "tags": ["menu", " summer ", ""], "url_hash": "summer-menu"}
    assert qrcode.create_qr_code(params, api_key="k") == {"qrid": "Q1"}
    assert sent["folder"] == 12 and sent["tags"] == "menu,summer" and sent["url_hash"] == "summer-menu"


def test_tags_string_is_left_as_is():
    assert qrcode._json_fields({"tags": "a,b"})["tags"] == "a,b"


def test_schema_documents_the_new_fields():
    props = CREATE_QR_PARAMS_SCHEMA["properties"]
    assert {"folder", "tags", "url_hash"} <= set(props)
    # The app's and the backend's rule: 4–50, and the backend's reserved words.
    assert props["url_hash"]["minLength"] == 4 and props["url_hash"]["maxLength"] == 50
    assert {"admin", "api", "pdfjs"} <= set(props["url_hash"]["not"]["enum"])

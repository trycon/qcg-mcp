"""update_qr_code is a partial update (PATCH): only the fields being changed are sent, the code keeps the rest.

The full update (PUT) needed every required field, and a rename from Scova's confirm card failed after Confirm
with "some required information was missing" (F10).
"""
from unittest.mock import MagicMock, patch

import qrcode as qr
from mcp_http.dispatcher import execute_tool
from mcp_http.registry import list_mcp_tools


def _resp(status, body):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = body
    r.text = str(body)
    r.headers = {"content-type": "application/json"}
    return r


def test_rename_patches_only_the_name():
    with patch.object(qr.requests, "get") as get, patch.object(qr.requests, "put") as put, \
            patch.object(qr.requests, "patch", return_value=_resp(200, {"qrid": "Q1", "name": "New"})) as patch_:
        out = qr.update_qr_code("Q1", {"name": "New"}, api_key="Token t")
    get.assert_not_called()
    put.assert_not_called()
    assert patch_.call_args.args[0].endswith("/qr/Q1/")
    assert patch_.call_args.kwargs["json"] == {"name": "New"}
    assert out == {"qrid": "Q1", "name": "New"}


def test_destination_only_change_sends_only_info():
    with patch.object(qr.requests, "patch", return_value=_resp(200, {})) as patch_:
        qr.update_qr_code("Q1", {"info": '{"type":"url","data":{"url":"https://x.test"}}'}, api_key="Token t")
    assert patch_.call_args.kwargs["json"] == {"info": '{"type":"url","data":{"url":"https://x.test"}}'}


def test_unknown_code_is_reported_as_an_error():
    with patch.object(qr.requests, "patch", return_value=_resp(404, {"detail": "Not found."})):
        out = qr.update_qr_code("Qnope", {"name": "x"}, api_key="Token t")
    assert out["status_code"] == 404


def test_nothing_to_change_is_an_error_not_a_request():
    with patch.object(qr.requests, "patch") as patch_:
        out = qr.update_qr_code("Q1", {}, api_key="Token t")
    patch_.assert_not_called()
    assert "error" in out


def test_schema_requires_only_the_id():
    schema = next(t for t in list_mcp_tools() if t["name"] == "update_qr_code")["inputSchema"]
    assert schema["required"] == ["qrid"]


def test_fields_given_next_to_qrid_are_sent():
    """Scova's confirm card sends {"qrid", "name"} without a params object."""
    with patch.object(qr.requests, "patch", return_value=_resp(200, {"qrid": "Q1", "name": "Scova Created Test P1"})) as patch_:
        execute_tool("update_qr_code", {"qrid": "Q1", "name": "Scova Created Test P1"}, "Token t")
    assert patch_.call_args.kwargs["json"] == {"name": "Scova Created Test P1"}


def test_params_win_over_fields_next_to_qrid():
    with patch.object(qr.requests, "patch", return_value=_resp(200, {})) as patch_:
        execute_tool("update_qr_code", {"qrid": "Q1", "name": "a", "params": {"name": "b"}, "unrelated": 1}, "Token t")
    assert patch_.call_args.kwargs["json"] == {"name": "b"}

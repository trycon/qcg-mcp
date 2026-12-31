"""bulk_download_qr_codes / get_bulk_download_status (A35): the app's bulk download job, and the ZIP's real link.
The Scanova API is faked at requests.request; the wait is driven by a fake clock, so nothing sleeps."""

import json

import pytest

import mcp_http.bulk_download_tools as bulk
import scanova_api
from mcp_http.annotations import annotations_for
from mcp_http.dispatcher import execute_tool

KEY = "key123"
ZIP = "https://bucket.s3.amazonaws.com/bulk_operation/download/QR%20Codes-abc.zip"


class _Resp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body
        self.text = json.dumps(body)

    def json(self):
        return self._body


@pytest.fixture
def api(monkeypatch):
    calls, answers = [], {}

    def fake(method, url, headers=None, params=None, json=None, timeout=None):
        path = url.split("/", 3)[-1]
        calls.append({"method": method, "path": path, "params": params or {}, "body": json})
        queue = answers.get((method, path))
        answer = queue.pop(0) if isinstance(queue, list) and len(queue) > 1 else (queue[0] if isinstance(queue, list) else queue)
        return answer if isinstance(answer, _Resp) else _Resp(200, answer)

    clock = {"t": 0.0}
    monkeypatch.setattr(scanova_api.requests, "request", fake)
    monkeypatch.setattr(bulk, "_clock", lambda: clock["t"])
    monkeypatch.setattr(bulk, "_sleep", lambda s: clock.__setitem__("t", clock["t"] + s))
    fake.calls, fake.answers = calls, answers
    return fake


def _row(**kw):
    return {"operation_id": "op1", "count": 2, "status": "new", "result_file": None, "progress": 40,
            "failed_count": 0, "log_file": None, "error_message": None, **kw}


def test_starts_the_app_job_and_returns_the_zip_link(api):
    api.answers[("POST", "bulk-operation/download/")] = {"operation_id": "op1", "message": ["in progress"]}
    api.answers[("GET", "bulk-operation/")] = [{"results": [_row()]}, {"results": [_row(status="completed", result_file=ZIP)]}]
    out = execute_tool("bulk_download_qr_codes", {"qr_code_ids": ["Qa", "Qb"], "format": "png", "size": 1200}, KEY)
    assert api.calls[0]["body"] == {"qr_id_list": ["Qa", "Qb"], "result_file_format": "png", "result_file_size": 1200}
    assert out["status"] == "ready" and out["download_url"] == ZIP and out["file_name"] == "QR Codes-abc.zip"
    assert (out["count"], out["format"], out["expires_at"], out["failed"]) == (2, "png", None, {"count": 0})


def test_vector_format_sends_no_size_and_for_print_keeps_colours(api):
    api.answers[("POST", "bulk-operation/download/")] = {"operation_id": "op1"}
    api.answers[("GET", "bulk-operation/")] = {"results": [_row(status="completed", result_file=ZIP)]}
    out = execute_tool("bulk_download_qr_codes", {"qr_code_ids": ["Qa"], "format": "svg", "for_print": True}, KEY)
    assert api.calls[0]["body"] == {"qr_id_list": ["Qa"], "result_file_format": "svg"}
    assert "own colours" in out["format_note"]


def test_still_processing_at_the_timeout_gives_the_operation_id(api):
    api.answers[("POST", "bulk-operation/download/")] = {"operation_id": "op1"}
    api.answers[("GET", "bulk-operation/")] = {"results": [_row()]}
    out = execute_tool("bulk_download_qr_codes", {"qr_code_ids": ["Qa"]}, KEY)
    assert out["status"] == "processing" and out["operation_id"] == "op1" and out["download_url"] is None
    polls = [c for c in api.calls if c["method"] == "GET"]
    assert 1 < len(polls) <= bulk.WAIT_S // bulk.POLL_EVERY_S + 1


def test_partial_result_reports_the_left_out_codes(api):
    api.answers[("GET", "bulk-operation/")] = {"results": [_row(status="partially_completed", result_file=ZIP,
                                                                failed_count=1, log_file="https://b/log.csv")]}
    out = execute_tool("get_bulk_download_status", {"operation_id": "op1"}, KEY)
    assert out["status"] == "partially_ready" and out["download_url"] == ZIP
    assert out["failed"] == {"count": 1, "log_url": "https://b/log.csv"}


def test_failed_job_says_why(api):
    api.answers[("GET", "bulk-operation/")] = {"results": [_row(status="failed", error_message="Bulk download produced zero valid QR images")]}
    out = execute_tool("get_bulk_download_status", {"operation_id": "op1"}, KEY)
    assert out["status"] == "failed" and "zero valid" in out["message"]


def test_status_reads_later_pages(api):
    api.answers[("GET", "bulk-operation/")] = [
        {"results": [_row(operation_id="other")], "next": "x"},
        {"results": [_row(status="completed", result_file=ZIP)], "next": None},
    ]
    assert execute_tool("get_bulk_download_status", {"operation_id": "op1"}, KEY)["download_url"] == ZIP
    assert [c["params"]["page"] for c in api.calls] == [1, 2]


def test_refused_start_carries_the_reason(api):
    api.answers[("POST", "bulk-operation/download/")] = _Resp(400, {"file": ["Bulk operation limit exceeded."]})
    out = execute_tool("bulk_download_qr_codes", {"qr_code_ids": ["Qa"]}, KEY)
    assert out["message"] == "The download wasn't started: file: Bulk operation limit exceeded."


def test_bad_inputs_call_nothing(api):
    assert "format" in execute_tool("bulk_download_qr_codes", {"qr_code_ids": ["Qa"], "format": "gif"}, KEY)["error"]
    assert "size" in execute_tool("bulk_download_qr_codes", {"qr_code_ids": ["Qa"], "size": 100}, KEY)["error"]
    assert "qr_code_ids" in execute_tool("bulk_download_qr_codes", {"qr_code_ids": []}, KEY)["error"]
    assert "error" in execute_tool("bulk_download_qr_codes", {"qr_code_ids": ["Qa"]}, None)
    assert api.calls == []


def test_starting_a_job_is_additive_and_status_is_read_only():
    # Starting a job records a bulk operation and may use quota: additive, never destructive.
    start = annotations_for("bulk_download_qr_codes")
    assert start["readOnlyHint"] is False and start["destructiveHint"] is False
    assert annotations_for("get_bulk_download_status")["readOnlyHint"] is True

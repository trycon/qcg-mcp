"""Several QR codes as one ZIP, through the app's own bulk download (A35).

The app's Bulk Operations → Download and the QR list's download panel both start a server-side job:
POST bulk-operation/download/ {qr_id_list, result_file_format, result_file_size} (qcg-backend BODownloadView), which
answers with an operation_id and builds the ZIP in the background. The job's row in the tracking list
(GET bulk-operation/, newest first: BulkOperationTrackingSerializer) carries its status and, once done, result_file —
the ZIP's S3 link, unsigned (AWS_QUERYSTRING_AUTH is False), so it has no expiry to report. Codes that couldn't be
drawn are counted in failed_count and listed in log_file; the API names no failed code on its own.

bulk_download_qr_codes starts the job and waits a bounded time for it; get_bulk_download_status reads a job later.
Both answer with the real link, never "go to Bulk Operations".
"""

import time
from urllib.parse import unquote, urlsplit

from api_response import error_text, field_error, missing_fields
from mcp_http.more_tools import MoreTool, _input, _object
from scanova_api import scanova

FORMATS = ("png", "jpg", "svg", "pdf", "eps")
# BulkOperation.result_file_size's validators; the app's own picker uses the same range.
MIN_SIZE, MAX_SIZE, DEFAULT_SIZE = 300, 6000, 500
# The plan's BULK_OPERATION quota is the real cap (the backend refuses past it); this only keeps one call sane.
MAX_CODES = 1000
# How long bulk_download_qr_codes waits for the ZIP before answering "processing" with the operation_id.
WAIT_S = 60
POLL_EVERY_S = 3
# Tracking-list pages read to find a job (it is newest first, so a job just started is on the first).
STATUS_PAGES = 3
STATUS_PAGE_SIZE = 50

_sleep = time.sleep
_clock = time.monotonic


def _job_row(operation_id: str, api_key: str):
    """(the job's tracking row or None, error or None)."""
    for page in range(1, STATUS_PAGES + 1):
        out = scanova("GET", "bulk-operation/", api_key, params={"page": page, "page_size": STATUS_PAGE_SIZE})
        if isinstance(out, dict) and "error" in out:
            return None, out
        rows = out.get("results") if isinstance(out, dict) else out
        if not isinstance(rows, list):
            return None, None
        for row in rows:
            if isinstance(row, dict) and row.get("operation_id") == operation_id:
                return row, None
        if not (isinstance(out, dict) and out.get("next")):
            break
    return None, None


def _file_name(url):
    return unquote(urlsplit(url).path.rsplit("/", 1)[-1]) if url else None


def bulk_result(operation_id: str, row: dict | None, fmt: str | None = None) -> dict:
    """The shape both tools answer with, from the job's tracking row."""
    if row is None:
        return {"status": "processing", "operation_id": operation_id, "download_url": None,
                "note": "The download job isn't listed yet: ask again with get_bulk_download_status in a moment."}
    state = row.get("status")
    url = row.get("result_file") or None
    failed_count = row.get("failed_count") or 0
    out = {
        "operation_id": operation_id,
        "count": row.get("count"),
        "format": fmt,
        "download_url": None,
        "file_name": None,
        # result_file is an unsigned S3 link: it doesn't expire.
        "expires_at": None,
        "failed": {"count": failed_count, "log_url": row.get("log_file") or None} if failed_count else {"count": 0},
    }
    if state in ("completed", "partially_completed") and url:
        out.update(status="ready" if state == "completed" else "partially_ready", download_url=url, file_name=_file_name(url))
        if failed_count:
            out["note"] = (f"{failed_count} of the codes couldn't be included; log_url lists them. "
                           "The ZIP has the rest.")
        return out
    if state == "failed":
        out.update(status="failed", message=row.get("error_message") or "The bulk download failed.")
        return out
    out.update(status="processing", progress=row.get("progress"),
               note="The ZIP is still being made: ask again with get_bulk_download_status and this operation_id.")
    return out


def _wait(operation_id: str, api_key: str, fmt: str | None) -> dict:
    deadline = _clock() + WAIT_S
    while True:
        row, err = _job_row(operation_id, api_key)
        if err:
            return {**err, "operation_id": operation_id, "message": "Couldn't read the download job: " + error_text(err)}
        result = bulk_result(operation_id, row, fmt)
        if result["status"] != "processing" or _clock() + POLL_EVERY_S > deadline:
            return result
        _sleep(POLL_EVERY_S)


def bulk_download_qr_codes(a: dict, api_key: str):
    if err := missing_fields(a, "qr_code_ids"):
        return err
    ids = a.get("qr_code_ids")
    if not isinstance(ids, list):
        return field_error("qr_code_ids", "Give a list of qrids.")
    ids = [str(i).strip() for i in ids if str(i).strip()]
    if not ids:
        return field_error("qr_code_ids", "Give at least one qrid.")
    if len(ids) > MAX_CODES:
        return field_error("qr_code_ids", f"At most {MAX_CODES} codes in one download.")
    fmt = str(a.get("format") or "png").lower()
    if fmt == "jpeg":
        fmt = "jpg"
    if fmt not in FORMATS:
        return field_error("format", f"Use one of: {', '.join(FORMATS)}.")
    body = {"qr_id_list": ids, "result_file_format": fmt}
    note = None
    if fmt in ("png", "jpg"):
        size = a.get("size", DEFAULT_SIZE)
        if not isinstance(size, int) or not MIN_SIZE <= size <= MAX_SIZE:
            return field_error("size", f"size is the image width in pixels, {MIN_SIZE} to {MAX_SIZE}.")
        body["result_file_size"] = size
    # The single-code rule (download_qr_code): a print request never turns a chosen format into something else. A bulk
    # job has no black-and-white print mode at all, so every format keeps the codes' own colours.
    if a.get("for_print") in (True, "true", 1):
        note = (f"Sent as {fmt.upper()} in the codes' own colours: bulk downloads have no black-and-white print "
                "version." + (" SVG, EPS and PDF are vector files that print sharply at any size." if fmt in ("svg", "eps", "pdf") else ""))
    started = scanova("POST", "bulk-operation/download/", api_key, body=body)
    if not isinstance(started, dict) or "error" in started:
        if isinstance(started, dict):
            return {**started, "message": "The download wasn't started: " + error_text(started)}
        return {"error": "The download wasn't started: Scanova gave no answer."}
    operation_id = started.get("operation_id")
    if not operation_id:
        return {"error": "The download wasn't started: Scanova gave no operation id."}
    result = _wait(operation_id, api_key, fmt)
    if note:
        result["format_note"] = note
    return result


def get_bulk_download_status(a: dict, api_key: str):
    if err := missing_fields(a, "operation_id"):
        return err
    operation_id = str(a["operation_id"]).strip()
    row, err = _job_row(operation_id, api_key)
    if err:
        return {**err, "message": "Couldn't read the download job: " + error_text(err)}
    if row is None:
        # Not in the newest jobs: it may be old, another account's, or a mistyped id.
        result = bulk_result(operation_id, None)
        result["note"] = ("No recent download job has this operation_id. Check the id; a job started just now can "
                          "take a few seconds to appear.")
        return result
    # The tracking row doesn't carry the format; the ZIP's own name and contents show it.
    return bulk_result(operation_id, row, row.get("result_file_format"))


_RESULT = _object({
    "status": {"type": "string", "description": "ready, partially_ready, processing or failed"},
    "operation_id": {"type": "string"},
    "download_url": {"type": ["string", "null"], "description": "The ZIP's link, as Scanova stores it"},
    "file_name": {"type": ["string", "null"]},
    "count": {"type": ["integer", "null"]},
    "format": {"type": ["string", "null"]},
    "expires_at": {"type": ["string", "null"]},
    "failed": {"type": "object", "description": "count of codes left out, and log_url listing them"},
    "progress": {"type": ["number", "null"]},
    "note": {"type": "string"},
    "format_note": {"type": "string"},
    "message": {"type": "string"},
})

BULK_DOWNLOAD_TOOLS = [
    MoreTool(
        "bulk_download_qr_codes", "Download several QR codes as a ZIP", (
            "Download several QR codes at once as one ZIP, through the app's bulk download. Waits up to about a "
            "minute: status ready gives download_url (the ZIP's link: give it to the user as is), file_name, count "
            "and format; failed counts codes left out. status processing gives an operation_id: check it later "
            "with get_bulk_download_status. Never send the user to Bulk Operations instead of giving the link."
        ), "QR codes", "bulk-operation/download/",
        _input({
            "qr_code_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": MAX_CODES,
                            "description": "The codes' qrids (the plan's bulk operation limit applies)"},
            "format": {"type": "string", "enum": list(FORMATS), "description": "File format of each code (default png)"},
            "size": {"type": "integer", "minimum": MIN_SIZE, "maximum": MAX_SIZE,
                     "description": f"Width in pixels for png/jpg (default {DEFAULT_SIZE}); vector formats ignore it"},
            "for_print": {"type": "boolean", "description": (
                "Meant for printing. Bulk downloads keep the codes' own colours in every format (there is no "
                "black-and-white version): pick svg, eps or pdf for print.")},
        }, ("qr_code_ids",)),
        _RESULT, bulk_download_qr_codes,
    ),
    MoreTool(
        "get_bulk_download_status", "Check a bulk download", (
            "The state of a bulk download started by bulk_download_qr_codes, by its operation_id: when ready, "
            "download_url is the ZIP's link."
        ), "QR codes", "bulk-operation/",
        _input({"operation_id": {"type": "string", "description": "The operation_id bulk_download_qr_codes gave"}},
               ("operation_id",)),
        _RESULT, get_bulk_download_status,
    ),
]
BULK_DOWNLOAD_TOOL_NAMES = {t.name for t in BULK_DOWNLOAD_TOOLS}

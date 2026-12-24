"""
Normalize every Scanova tool response into a stable, machine-parseable JSON schema.

Output shape (all keys always present, except `raw`):
{
    "ok":         bool,
    "status_code": int,
    "endpoint":   str | null,
    "request_id": any | null,
    "data":       dict | list | null,
    "pagination": {"count": int, "next": int|null, "previous": int|null} | null,
    "error":      any | null,
    "raw":        any        (error envelopes only: on success it repeated `data` and doubled the output)
}

Plain text that can't be parsed is a message: {"ok": true, "message": <text>} as `data`.
(It used to be a parse_error 500 "fallback shape", which made a 2xx text answer look like a failure.)
"""

import ast
import json
import re
from functools import lru_cache

from mcp_http.more_tools import MORE_TOOLS
from mcp_http.page_tools import PAGE_TOOL_NAMES
from mcp_http.readable import QR_RESULT_TOOLS, readable_qr

# Map tool names to the Scanova API endpoint path (informational, not used for routing)
_TOOL_ENDPOINTS = {
    # QR codes
    "create_qr_code":          "qr/",
    "list_qr_codes":           "qr/",
    "update_qr_code":          "qr/{qrid}/",
    "retrieve_qr_code":        "qr/{qrid}/",
    "download_qr_code":        "qr/{qrid}/download/",
    "activate_qr_code":        "qr/{qrid}/",
    "deactivate_qr_code":      "qr/{qrid}/",
    "delete_qr_code":          "qr/{qrid}/",
    "get_qr_categories":       "qr/category/",
    "download_qr_printable":   "qr/{qrid}/download/",
    "attach_form_to_qr":       "qr/{qrid}/",
    "detach_form_from_qr":     "qr/{qrid}/",
    "attach_lead_list_to_qr":  "qr/{qrid}/",
    "detach_lead_list_from_qr":"qr/{qrid}/",
    "get_qr_design_options":   "(local)",
    "set_qr_design":           "qr/{qrid}/",
    # Analytics
    "get_account_stats":       "auth/stats/",
    "get_qr_analytics":        "analytics/qr/",
    "get_account_scan_breakdown": "analytics/qr/",
    "export_analytics":        "analytics/qr/export/",
    "export_raw_scans":        "analytics/qr/raw/",
    # Folders
    "create_folder":           "folder/",
    "list_folders":            "folder/",
    "update_folder":           "folder/{id}/",
    "delete_folder":           "folder/{id}/",
    "move_qr_codes_to_folder":    "folder/{id}/bulk_move/",
    "unassign_qr_codes_from_folder": "folder/{id}/bulk_unassign/",
    # Forms
    "list_forms":              "form/",
    "retrieve_form":           "form/{id}/",
    "update_form":             "form/{id}/",
    "delete_form":             "form/{id}/",
    # Leads
    "list_lead_lists":         "lead/",
    "retrieve_lead_list":      "lead/{id}/",
    "update_lead_list":        "lead/{id}/",
    "delete_lead_list":        "lead/{id}/",
    # Users
    "list_users":              "user/",
    "get_user":                "user/{id}/",
    "add_user":                "user/",
    "remove_user":             "user/{id}/",
    "list_user_roles":         "multi-users/access-levels/",
    "update_user_role":        "user/{id}/",
    # Docs bridge
    "probe_docs_mcp":          "docs.scanova.io/mcp",
    "query_docs":              "docs.scanova.io/mcp",
    # One-endpoint tools declared in more_tools.py
    **{t.name: t.endpoint for t in MORE_TOOLS},
}

# Keys containing large binary payloads — excluded from `raw` to avoid doubling the payload
_BINARY_KEYS = frozenset({"data_base64"})


def _strip_binary(obj):
    """Return a copy of a dict with binary keys removed (for the raw field)."""
    if isinstance(obj, dict):
        return {k: v for k, v in obj.items() if k not in _BINARY_KEYS}
    return obj


# Auth-error substrings that indicate a 401
_AUTH_STRINGS = frozenset({
    "api key is required",
    "unauthorized",
    "authentication credentials were not provided",
    "invalid token",
})

# Substrings that map to specific status codes
_STATUS_HINTS = [
    ({"api request failed", "connection error", "timed out"}, 503),
    ({"not found"}, 404),
    ({"permission denied", "forbidden"}, 403),
]


def _infer_status_code(raw: dict, ok: bool) -> int:
    if ok:
        return 200
    # The real HTTP status, when the API module kept it (api_response.api_result).
    status = raw.get("status_code")
    if isinstance(status, int) and 400 <= status <= 599:
        return status
    err = raw.get("error") or raw.get("detail") or ""
    if isinstance(err, dict):
        # DRF / JSON-RPC error object
        code = err.get("code")
        if isinstance(code, int) and 100 <= code <= 599:
            return code
        err = str(err)
    if isinstance(err, str):
        lower = err.lower()
        for hint_set, code in _STATUS_HINTS:
            if any(h in lower for h in hint_set):
                return code
        if any(a in lower for a in _AUTH_STRINGS):
            return 401
    # DRF validation errors arrive as dicts with field names
    if isinstance(raw, dict) and not raw.get("error") and not raw.get("success"):
        return 422
    return 400


def _parse_python_literal(text: str):
    """
    Try to parse a Python-repr string (None, True/False, single-quoted keys, etc.)
    using ast.literal_eval and return the result, or None on failure.
    """
    try:
        return ast.literal_eval(text.strip())
    except Exception:
        return None


def _try_parse_string(value: str):
    """
    Try to parse a string value as JSON, then as a Python literal.
    Returns the parsed object or None if both fail.
    """
    stripped = value.strip()
    if not (stripped.startswith("{") or stripped.startswith("[")):
        return None
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass
    return _parse_python_literal(stripped)


def _expand_string_fields(obj):
    """
    Walk a dict; any string value that looks like embedded JSON or Python repr is
    replaced by its parsed form, under the same key. (It used to come back twice, as
    `<key>_raw` and `<key>_parsed`, doubling large payloads such as a page's `info`.)
    Non-string fields and unparseable strings are left untouched.
    """
    if not isinstance(obj, dict):
        return obj
    out = {}
    for k, v in obj.items():
        if isinstance(v, str):
            parsed = _try_parse_string(v)
            if parsed is not None:
                out[k] = parsed
                continue
        out[k] = v
    return out


def _extract_page_number(url_or_val) -> int | None:
    """Extract a page number from a URL query string, an integer, or a numeric string."""
    if url_or_val is None:
        return None
    if isinstance(url_or_val, int):
        return url_or_val
    if isinstance(url_or_val, str):
        m = re.search(r"[?&]page=(\d+)", url_or_val)
        if m:
            return int(m.group(1))
        try:
            return int(url_or_val)
        except ValueError:
            pass
    return None


def _unwrap_jsonrpc(raw: dict, tool_name: str) -> dict | None:
    """
    If `raw` is a JSON-RPC envelope, unwrap it and return the normalized inner payload.
    Returns None if `raw` is not a JSON-RPC envelope.
    """
    if "jsonrpc" not in raw:
        return None

    request_id = raw.get("id")

    if "error" in raw:
        err = raw["error"]
        code = err.get("code", 400) if isinstance(err, dict) else 400
        return {
            "ok": False,
            "status_code": code if isinstance(code, int) and 100 <= code <= 599 else 400,
            "endpoint": _TOOL_ENDPOINTS.get(tool_name),
            "request_id": request_id,
            "data": None,
            "pagination": None,
            "error": err,
            "raw": _strip_binary(raw),
        }

    inner = raw.get("result", {})

    # MCP tool-call result: result.content[0].text may contain Python repr
    if isinstance(inner, dict) and "content" in inner:
        content = inner["content"]
        if content and isinstance(content, list) and content[0].get("type") == "text":
            text = content[0]["text"]
            parsed = None
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                parsed = _parse_python_literal(text)
            if parsed is not None:
                inner = parsed

    # Recurse on the unwrapped payload (may itself be another envelope or a plain dict)
    result = normalize(inner, tool_name)
    result["request_id"] = request_id
    return result


def _is_drf_field_errors(raw: dict) -> bool:
    """DRF's validation-error body: each field maps to a non-empty list of message strings — and only on a 4xx.
    A 2xx body can look the same ({"tags": ["vip", "menu"]} after update_qr_tags) and is a success; api_result
    passes a 2xx body through as it is (no status_code) and marks every failure with its status_code."""
    status = raw.get("status_code")
    if not (isinstance(status, int) and 400 <= status < 500):
        return False
    fields = {k: v for k, v in raw.items() if k != "status_code"}
    return bool(fields) and all(
        isinstance(v, list) and v and all(isinstance(m, str) for m in v)
        for v in fields.values()
    )


@lru_cache(maxsize=1)
def _paged_tools() -> frozenset:
    """The list tools: those that take a `page`."""
    from mcp_http.registry import list_mcp_tools  # the registry is built from more_tools too; import it late

    return frozenset(t["name"] for t in list_mcp_tools() if "page" in (t["inputSchema"].get("properties") or {}))


# Tools whose result is built in this server (not a Scanova API response), with list-valued fields.
_REPORT_TOOLS = {"preview_qr_design", "get_qr_design_options", *PAGE_TOOL_NAMES}


def normalize(raw, tool_name: str) -> dict:
    """
    Convert any raw Scanova tool result into the stable output schema.

    Handles:
    - Plain dicts returned by API modules
    - Python repr strings (ast.literal_eval)
    - JSON strings
    - JSON-RPC envelopes (jsonrpc + id + result/error)
    - MCP content envelopes with Python repr inside content[0].text
    - Paginated lists (count + results)
    - Nested string-encoded JSON / Python repr in field values
    - Auth errors, validation errors, network errors
    """
    endpoint = _TOOL_ENDPOINTS.get(tool_name)

    # ------------------------------------------------------------------ #
    # 1. Coerce the input to a Python object
    # ------------------------------------------------------------------ #
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            parsed = _parse_python_literal(raw)
            # Plain text that isn't JSON or a Python literal is a message: a 2xx answered in text ("Tags updated")
            # is a success, not a parse failure (errors keep their status in api_result's {"error", "status_code"}).
            raw = parsed if parsed is not None else {"ok": True, "message": raw}

    # Wrap bare scalars
    if not isinstance(raw, (dict, list)):
        raw = {"value": raw}

    # ------------------------------------------------------------------ #
    # 2. Unwrap JSON-RPC envelopes
    # ------------------------------------------------------------------ #
    if isinstance(raw, dict) and "jsonrpc" in raw:
        unwrapped = _unwrap_jsonrpc(raw, tool_name)
        if unwrapped is not None:
            return unwrapped

    # ------------------------------------------------------------------ #
    # 3. Bare list — treat as a successful result set
    # ------------------------------------------------------------------ #
    if isinstance(raw, list):
        return {
            "ok": True,
            "status_code": 200,
            "endpoint": endpoint,
            "request_id": None,
            "data": raw,
            "pagination": None,
            "error": None,
        }

    # ------------------------------------------------------------------ #
    # 4. Determine ok / error
    # ------------------------------------------------------------------ #
    local_error = raw.get("error")
    ok_field = raw.get("ok")        # docs_client uses {"ok": bool}
    success_field = raw.get("success")  # some endpoints use {"success": True}

    is_error = (
        local_error is not None
        or ok_field is False
        or (success_field is False and "error" in raw)
    )

    # DRF validation errors: dict with field-name keys, no "error" top-level key,
    # no "count"/"results" — treated as 422. Not for tools computed here
    # (_REPORT_TOOLS): they legitimately return lists (checks, patterns), and a
    # preview read as a failure meant clients never showed it.
    #
    # Only DRF's own shape counts: every value a non-empty list of messages
    # ({"name": ["This field is required."]}). "Any list value" used to be
    # enough, so every successful analytics breakdown ({"qr": [["Menu", 12]],
    # "qr_meta": {...}}) and the scan overview ({"last_months": [...]}) came
    # back as a 422 tool error, and assistants retried them until they gave up.
    is_validation_error = (
        not is_error
        and tool_name not in _REPORT_TOOLS
        and "count" not in raw
        and "results" not in raw
        and success_field is None
        and ok_field is None
        and not raw.get("id")  # avoid false-positive on QR code objects
        and _is_drf_field_errors(raw)
    )

    # A page past the end of a list: DRF's paginator answers 404 {"detail": "Invalid page."}. That is the end of
    # the list, not a failure, so it comes back as an empty page with no next one (assistants paging through a
    # list used to stop on a tool error).
    if (
        is_error
        and raw.get("status_code") == 404
        and local_error == {"detail": "Invalid page."}
        and tool_name in _paged_tools()
    ):
        return {
            "ok": True,
            "status_code": 200,
            "endpoint": endpoint,
            "request_id": None,
            "data": [],
            "pagination": {"next": None, "previous": None},
            "error": None,
        }

    if is_error:
        return {
            "ok": False,
            "status_code": _infer_status_code(raw, False),
            "endpoint": endpoint,
            "request_id": None,
            "data": None,
            "pagination": None,
            "error": local_error if local_error is not None else raw,
            "raw": _strip_binary(raw),
        }

    if is_validation_error:
        return {
            "ok": False,
            "status_code": 422,
            "endpoint": endpoint,
            "request_id": None,
            "data": None,
            "pagination": None,
            "error": raw,
            "raw": _strip_binary(raw),
        }

    # ------------------------------------------------------------------ #
    # 5. Success — paginated list?
    # ------------------------------------------------------------------ #
    if "count" in raw and "results" in raw:
        results = raw["results"]
        expanded = [
            _expand_string_fields(r) if isinstance(r, dict) else r
            for r in results
        ]
        if tool_name in QR_RESULT_TOOLS:
            expanded = [readable_qr(r) for r in expanded]
        return {
            "ok": True,
            "status_code": 200,
            "endpoint": endpoint,
            "request_id": None,
            # drafts/published: list_qr_codes' split of count (analytics.QR_COUNT_RULE).
            "data": {"count": raw["count"], **{k: raw[k] for k in ("drafts", "published") if k in raw}, "results": expanded},
            "pagination": {
                "count": raw["count"],
                "next": _extract_page_number(raw.get("next")),
                "previous": _extract_page_number(raw.get("previous")),
            },
            "error": None,
        }

    # ------------------------------------------------------------------ #
    # 6. Success — single object or flat result
    # ------------------------------------------------------------------ #
    return {
        "ok": True,
        "status_code": 200,
        "endpoint": endpoint,
        "request_id": None,
        "data": readable_qr(_expand_string_fields(raw)) if tool_name in QR_RESULT_TOOLS else _expand_string_fields(raw),
        "pagination": None,
        "error": None,
    }

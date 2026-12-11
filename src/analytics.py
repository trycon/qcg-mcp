import base64
import requests
from config import SCANOVA_BASE_URL
from api_response import api_result
from scanova_api import scanova

_BASE = SCANOVA_BASE_URL.rstrip("/")


def _headers(api_key: str) -> dict:
    return {"Authorization": api_key, "Content-Type": "application/json"}


def _auth_error():
    return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}


# One rule for "how many QR codes" in every tool that counts them (get_account_stats, list_qr_codes,
# get_analytics_overview), so the same question gets the same number (F5: 16 vs 17 vs 22). It is the app's: the QR
# Codes list (and its "All QR Codes" badge) counts every code, drafts included. A draft is a page-builder code that
# was never published (qcg-backend QRCode.is_currently_draft; the list's status=draft filter). auth/stats'
# total_qr_count is the plan-quota count instead: it leaves out drafts and GS1 codes, which have their own allowances.
QR_COUNT_RULE = (
    "Code counts follow the app's QR Codes list: every code, drafts included (a draft is a page-builder code that was "
    "never published). `drafts` is how many of them are drafts and `published` how many are not. get_account_stats, "
    "list_qr_codes and get_analytics_overview all count this way; quote these numbers for \"how many QR codes\"."
)


def draft_count(api_key: str, filters: dict = None):
    """How many of the codes the QR Codes list shows (with `filters`, e.g. search) are drafts; None if unknown."""
    out = scanova("GET", "qr/", api_key, params={**(filters or {}), "status": "draft", "page_size": 1})
    count = out.get("count") if isinstance(out, dict) else None
    return count if isinstance(count, int) else None


def qr_code_counts(api_key: str) -> dict | None:
    """{qr_codes, drafts, published} by QR_COUNT_RULE: the list's own count and its drafts; None if either is unknown."""
    listed = scanova("GET", "qr/", api_key, params={"page_size": 1})
    total = listed.get("count") if isinstance(listed, dict) else None
    drafts = draft_count(api_key)
    if not isinstance(total, int) or drafts is None:
        return None
    return {"qr_codes": total, "drafts": drafts, "published": total - drafts}


def get_account_stats(fields: list = None, api_key: str = None) -> dict:
    """GET /auth/stats/ — account-level usage counters, plus the code counts by QR_COUNT_RULE (qr_code_counts)."""
    if not api_key:
        return _auth_error()
    params = {}
    if fields:
        params["fields"] = ",".join(fields)
    try:
        resp = requests.get(f"{_BASE}/auth/stats/", headers=_headers(api_key), params=params)
        out = api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}
    if isinstance(out, dict) and "error" not in out:
        counts = qr_code_counts(api_key)
        if counts is not None:
            out = {**out, "qr_code_counts": counts}
    return out


def get_qr_analytics(filter_by: str, q: list, types: list, from_date: str, to_date: str,
                     exclude_bot_scan: bool = False, api_key: str = None) -> dict:
    """POST /analytics/qr/ — QR code performance metrics."""
    if not api_key:
        return _auth_error()
    params = {
        "type": ",".join(types),
        "from": from_date,
        "to": to_date,
        "exclude_bot_scan": exclude_bot_scan,
    }
    body = {"filter_by": filter_by, "q": q}
    try:
        resp = requests.post(f"{_BASE}/analytics/qr/", headers=_headers(api_key), params=params, json=body)
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}


def get_account_scan_breakdown(types: list, from_date: str, to_date: str,
                               exclude_bot_scan: bool = False, api_key: str = None) -> dict:
    """POST /analytics/qr/?all=true&overview=true — scan metrics across every QR code the caller can see.

    The backend (analytics/views.py) reads `all` from the query string and, with the q=['all'] sentinel,
    skips the per-qrid filter (services._build_qrid_filter_query include_all).
    """
    if not api_key:
        return _auth_error()
    params = {
        "type": ",".join(types),
        "from": from_date,
        "to": to_date,
        "exclude_bot_scan": exclude_bot_scan,
        "all": "true",
        # No 200-code cap (analytics/views.py), as top_qr_codes_by_scans asks: without it a big account's
        # breakdown stopped at 200 codes.
        "overview": "true",
    }
    body = {"filter_by": "qrid", "q": ["all"]}
    try:
        resp = requests.post(f"{_BASE}/analytics/qr/", headers=_headers(api_key), params=params, json=body)
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}


def export_analytics(filter_by: str, q: list, from_date: str, to_date: str,
                     file_format: str = "xlsx", exclude_bot_scan: bool = False,
                     api_key: str = None) -> dict:
    """POST /analytics/qr/export/ — export analytics as Excel or PDF."""
    if not api_key:
        return _auth_error()
    params = {
        "from": from_date,
        "to": to_date,
        "file_format": file_format,
        "exclude_bot_scan": exclude_bot_scan,
    }
    body = {"filter_by": filter_by, "q": q}
    try:
        resp = requests.post(f"{_BASE}/analytics/qr/export/", headers=_headers(api_key), params=params, json=body)
        if resp.status_code == 200:
            content_type = resp.headers.get("content-type", "application/octet-stream")
            return {
                "success": True,
                "content_type": content_type,
                "size_bytes": len(resp.content),
                "data_base64": base64.b64encode(resp.content).decode("utf-8"),
            }
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}


def export_raw_scans(filter_by: str, q: list, from_date: str, to_date: str,
                     file_format: str = "csv", scan_type: str = "raw",
                     exclude_bot_scan: bool = False, api_key: str = None) -> dict:
    """POST /analytics/qr/raw/ — export row-level scan logs."""
    if not api_key:
        return _auth_error()
    params = {
        "type": scan_type,
        "from": from_date,
        "to": to_date,
        "file_format": file_format,
        "exclude_bot_scan": exclude_bot_scan,
    }
    body = {"filter_by": filter_by, "q": q}
    try:
        resp = requests.post(f"{_BASE}/analytics/qr/raw/", headers=_headers(api_key), params=params, json=body)
        if resp.status_code == 200:
            content_type = resp.headers.get("content-type", "application/octet-stream")
            return {
                "success": True,
                "content_type": content_type,
                "size_bytes": len(resp.content),
                "data_base64": base64.b64encode(resp.content).decode("utf-8"),
            }
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}

import requests
from config import SCANOVA_BASE_URL
from api_response import api_result
from scanova_api import scanova

_BASE = SCANOVA_BASE_URL.rstrip("/")

# The plan quotas that cap QR codes (qcg-backend plans/checks.py _QR_COUNT_QUOTAS): TOTAL_QR_CODES caps all codes
# together, DYNAMIC_QR_CODES / STATIC_QR_CODES each type; a plan has the total, the per-type pair, or both. Each maps
# to its key in qr_code_limits and the auth/stats counter of codes that use it (drafts and GS1 codes excluded).
# The account_* counters are the whole account's (qcg-backend #3719): total/static/dynamic_qr_count follow a
# sub-user's access, but plan limits apply to the account. A backend without them leaves used/remaining unknown.
QR_LIMIT_QUOTAS = {
    "TOTAL_QR_CODES": ("total", "account_qr_count"),
    "DYNAMIC_QR_CODES": ("dynamic", "account_dynamic_qr_count"),
    "STATIC_QR_CODES": ("static", "account_static_qr_count"),
}
QR_LIMITS_NOTE = (
    "qr_code_limits: the plan's QR code caps. total (TOTAL_QR_CODES) caps all codes together; dynamic "
    "(DYNAMIC_QR_CODES) and static (STATIC_QR_CODES) cap each type. unlimited true means no cap. Before explaining a "
    "\"limit reached\" message, check it against these: a plan with unlimited caps has no such limit."
)


def _headers(api_key: str) -> dict:
    return {"Authorization": api_key, "Content-Type": "application/json"}


def _auth_error():
    return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}


def _number(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def qr_code_limits(plan: dict, stats: dict | None) -> dict:
    """{total|dynamic|static: {quota, limit, unlimited, used, remaining}} for the QR quotas the plan has (F82).
    limit/remaining are None when unlimited (-1); used/remaining are None when the usage counters aren't known."""
    out = {}
    for q in (plan or {}).get("quotas") or []:
        code = q.get("codename") if isinstance(q, dict) else None
        if code not in QR_LIMIT_QUOTAS:
            continue
        key, counter = QR_LIMIT_QUOTAS[code]
        limit = _number(q.get("value"))
        unlimited = limit is not None and limit < 0
        used = _number((stats or {}).get(counter))
        out[key] = {
            "quota": code,
            "limit": None if unlimited else limit,
            "unlimited": unlimited,
            "used": used,
            "remaining": None if unlimited or limit is None or used is None else max(limit - used, 0),
        }
    return out


def get_current_plan(api_key: str = None) -> dict:
    """GET /plans/current/ — active subscription plan, billing state, and full quota list, plus qr_code_limits (the
    QR code caps with their usage from auth/stats)."""
    if not api_key:
        return _auth_error()
    try:
        resp = requests.get(f"{_BASE}/plans/current/", headers=_headers(api_key))
        out = api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}
    if not isinstance(out, dict) or "error" in out or not isinstance(out.get("plan"), dict):
        return out
    if not any(isinstance(q, dict) and q.get("codename") in QR_LIMIT_QUOTAS for q in out["plan"].get("quotas") or []):
        return out
    stats = scanova("GET", "auth/stats/", api_key, params={"fields": ",".join(c for _, c in QR_LIMIT_QUOTAS.values())})
    limits = qr_code_limits(out["plan"], stats if isinstance(stats, dict) and "error" not in stats else None)
    return {**out, "qr_code_limits": limits, "qr_code_limits_note": QR_LIMITS_NOTE}

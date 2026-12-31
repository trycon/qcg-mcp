from datetime import datetime, timezone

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
    "qr_code_limits: the plan's QR code caps. total caps all codes together; dynamic and static cap each type. "
    "unlimited true means no cap. Before explaining a \"limit reached\" message, check it against these: a plan with "
    "unlimited caps has no such limit."
)

# Every limit the app's subscription screens show, by quota, with a readable name and where its usage comes from —
# the same sources the app reads (subscription/page-client.tsx UsageGrid: auth/stats counters; api/keys: the live
# key count; analytics/email-report: tracking/notification/; use-ai-credits: ai-assistance/token-usage/ plus
# top-ups). ("stats", field) is an auth/stats counter, ("count", path, params) a list endpoint's count, None unknown.
# The account-wide quotas count the account's usage, as qcg-backend's ExhaustCheck does.
PLAN_LIMITS = (
    ("TOTAL_QR_CODES", "QR Codes", ("stats", "account_qr_count")),
    ("DYNAMIC_QR_CODES", "Dynamic QR Codes", ("stats", "account_dynamic_qr_count")),
    ("STATIC_QR_CODES", "Static QR Codes", ("stats", "account_static_qr_count")),
    ("SHARED_USERS", "Users (team members)", ("stats", "shared_user_count")),
    ("CUSTOM_DOMAIN", "Custom domains", ("stats", "custom_domain_count")),
    ("LEAD_GENERATION", "Leads (lead lists)", ("stats", "lead_list_count")),
    ("CODE_SCANS", "Scans", ("stats", "total_scan_count")),
    ("MANAGEMENT_API", "API keys", ("count", "console/token/", {"environment": "live", "page_size": 1})),
    ("QR_ANALYTICS_EMAIL_REPORT", "Scheduled analytics email reports", ("count", "tracking/notification/", {"page_size": 1})),
    ("LEAD_EMAIL_REPORT", "Form response email alerts", None),
    ("AI_QR_TOKENS", "AI Studio credits (AI landing pages, per month)", ("ai_tokens",)),
    ("AI_QR_CODE", "AI QR Code designs", None),
    ("AI_ANALYTICS_LIMIT", "AI Insights (analytics questions)", None),
    ("QR_ANALYTICS_ADVANCED", "Advanced analytics", None),
    # A per-operation ceiling, not a running count (qcg-backend ExhaustCheck._PER_REQUEST_CODES): rows per bulk job.
    ("BULK_OPERATION", "Bulk operation batch size (QR codes per operation)", None),
    ("POWERED_BY_SCANOVA", "White label (no \"Powered by Scanova\" mark)", None),
)
_LABELS = {code: label for code, label, _ in PLAN_LIMITS}

# What to suggest when a limit isn't on the plan or is used up. Generic, plus the cases where the app's behaviour
# without the quota is worth saying (qcg-backend analytics/views.py and analytics/permissions.py AdvanceAnalyticsView:
# without QR_ANALYTICS_ADVANCED only total scan counts are served; every plan may query up to
# settings.ANALYTICS_LIMIT_DURATION = 730 days per request, from 2022-01-01).
_WHEN_MISSING = {
    "QR_ANALYTICS_ADVANCED": (
        "Without Advanced analytics the plan gets basic analytics: total scan counts only (no breakdown by date, "
        "location, device or browser), over any range up to 730 days per query. Upgrade for the breakdowns."
    ),
    "BULK_OPERATION": (
        "Split the job into batches no bigger than this limit, or upgrade for bigger batches."
    ),
    "POWERED_BY_SCANOVA": "Landing pages show the \"Powered by Scanova\" mark; upgrade to remove it.",
    "AI_QR_TOKENS": "Wait for the monthly reset (the first of the month), buy a credit top-up, or upgrade.",
}
_NOT_ON_PLAN = "Not included in this plan: upgrade on the Upgrade page to get it."
_USED_UP = "All used: free some up (delete or archive unused ones) or upgrade for a higher limit."

# SSO is no plan quota in qcg-backend: Scanova's team sets it up per account (authentication SSOSetup, WorkOS or
# BoxyHQ), in practice for Enterprise customers. Reported as a feature so it is never said to be "on the plan".
SSO_FEATURE = {
    "code": "SSO",
    "name": "Single sign-on (SSO)",
    "description": "Sign in through the company's identity provider (Okta, Microsoft Entra ID, Google Workspace…).",
    "status": "contact_sales",
    "when_missing": "SSO isn't a plan setting: Scanova's team sets it up for Enterprise accounts. Suggest contacting sales or support.",
}
_QR_LABELS = {"TOTAL_QR_CODES": "QR Codes (all types)", "DYNAMIC_QR_CODES": "Dynamic QR Codes", "STATIC_QR_CODES": "Static QR Codes"}

LIMITS_NOTE = (
    "limits: every plan limit the app shows, by name, as the app computes it. status is one of: not_on_plan (the "
    "plan doesn't include it: say it needs an upgrade, never that it is used up), used_up (included, nothing left), "
    "available, unlimited, included (an on/off feature that is on). limit is the plan's figure plus "
    "extra_from_topups. used null means usage couldn't be read: give the limit only. analytics_level is the scan "
    "analytics the plan has (as the Subscription page shows it); scans are never capped unless a Scans limit is "
    "listed. Quote these names and numbers, not plan.features or anything remembered. Each limit's description "
    "says what it unlocks and when_missing what to suggest; code is a machine key, never to be shown. sso says how "
    "single sign-on is obtained (it is not a plan quota)."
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


def _first_rows(plan: dict) -> dict:
    """codename → its quota row. A plan can carry two rows for one quota (production had two SHARED_USERS rows, 50
    and 20); the app (quota.service getQuotaInfo: find) and the backend (User.get_plan_quota: obj_list[0]) both use
    the first, so only that one is reported."""
    rows = {}
    for q in (plan or {}).get("quotas") or []:
        if isinstance(q, dict) and q.get("codename") and q["codename"] not in rows:
            rows[q["codename"]] = q
    return rows


def qr_code_limits(plan: dict, stats: dict | None) -> dict:
    """{total|dynamic|static: {quota, limit, unlimited, used, remaining}} for the QR quotas the plan has (F82).
    quota is the readable name. limit/remaining are None when unlimited (-1); used/remaining are None when the usage
    counters aren't known."""
    out = {}
    for code, q in _first_rows(plan).items():
        if code not in QR_LIMIT_QUOTAS:
            continue
        key, counter = QR_LIMIT_QUOTAS[code]
        limit = _number(q.get("value"))
        unlimited = limit is not None and limit < 0
        used = _number((stats or {}).get(counter))
        out[key] = {
            "quota": _QR_LABELS[code],
            "limit": None if unlimited else limit,
            "unlimited": unlimited,
            "used": used,
            "remaining": None if unlimited or limit is None or used is None else max(limit - used, 0),
        }
    return out


def _count(path: str, params: dict, api_key: str):
    out = scanova("GET", path, api_key, params=params)
    if isinstance(out, dict) and "error" not in out:
        return _number(out.get("count"))
    if isinstance(out, list):
        return len(out)
    return None


def _active_topups(api_key: str, now: datetime | None = None) -> dict:
    """codename → the remaining allowance of the account's unexpired top-ups (QuotaTopUp.active_remaining_total)."""
    out = scanova("GET", "plans/quota-topups/", api_key)
    items = out.get("results") if isinstance(out, dict) else out
    if not isinstance(items, list):
        return {}
    now = now or datetime.now(timezone.utc)
    totals: dict[str, int] = {}
    for t in items:
        if not isinstance(t, dict):
            continue
        quota = t.get("quota")
        code = t.get("quota_codename") or (quota.get("codename") if isinstance(quota, dict) else None)
        expires = t.get("expires_at")
        if expires:
            try:
                if datetime.fromisoformat(str(expires).replace("Z", "+00:00")) <= now:
                    continue
            except ValueError:
                pass
        left = _number(t.get("remaining"))
        if code and left:
            totals[code] = totals.get(code, 0) + left
    return totals


def limit_entry(name: str, row: dict | None, used, extra: int = 0) -> dict:
    """One limit as get_current_plan reports it, with a status that keeps "not on this plan" apart from "used up"."""
    if row is None:
        return {"name": name, "status": "not_on_plan", "limit": 0, "used": used, "remaining": 0,
                "status_text": f"{name}: not included in this plan."}
    value = _number(row.get("value"))
    if row.get("is_boolean"):
        on = bool(value)
        return {"name": name, "status": "included" if on else "not_on_plan",
                "status_text": f"{name}: included." if on else f"{name}: not included in this plan."}
    if value is not None and value < 0:
        return {"name": name, "status": "unlimited", "limit": None, "unlimited": True, "used": used, "remaining": None,
                "status_text": f"{name}: unlimited."}
    limit = (value or 0) + (extra or 0)
    entry = {"name": name, "limit": limit, "unlimited": False, "used": used}
    if extra:
        entry["extra_from_topups"] = extra
    if limit <= 0:
        return {**entry, "remaining": 0, "status": "not_on_plan", "status_text": f"{name}: not included in this plan."}
    if used is None:
        return {**entry, "remaining": None, "status": "available", "status_text": f"{name}: up to {limit}."}
    remaining = max(limit - used, 0)
    status = "used_up" if remaining == 0 else "available"
    text = f"{name}: all {limit} used." if status == "used_up" else f"{name}: {used} of {limit} used, {remaining} left."
    return {**entry, "remaining": remaining, "status": status, "status_text": text}


def analytics_level(rows: dict) -> str:
    """The scan analytics the plan has, as the Subscription page names it (page-client.tsx)."""
    def on(code):
        v = _number((rows.get(code) or {}).get("value"))
        return v is not None and v != 0

    if on("AI_ANALYTICS_LIMIT"):
        return "AI Insights"
    if on("QR_ANALYTICS_ADVANCED"):
        return "Advanced Analytics"
    if on("QR_ANALYTICS_OVERVIEW"):
        return "Basic Analytics"
    return "No Analytics"


def plan_limits(plan: dict, api_key: str) -> dict:
    """{"limits": [...], "analytics_level": …, "features": [...]} for the plan, with usage read from the account."""
    rows = _first_rows(plan)
    fields = sorted({src[1] for code, _, src in PLAN_LIMITS if src and src[0] == "stats" and code in rows})
    stats = scanova("GET", "auth/stats/", api_key, params={"fields": ",".join(fields)}) if fields else {}
    stats = stats if isinstance(stats, dict) and "error" not in stats else {}
    # Top-ups are sold for consumable quotas (QuotaTopUpPack: AI credits, scans); only read them when one is on the plan.
    topups = _active_topups(api_key) if any(c in rows for c in ("AI_QR_TOKENS", "CODE_SCANS")) else {}
    limits = []
    for code, name, source in PLAN_LIMITS:
        row = rows.get(code)
        if row is None and code in ("DYNAMIC_QR_CODES", "STATIC_QR_CODES", "TOTAL_QR_CODES", "CODE_SCANS", "AI_ANALYTICS_LIMIT"):
            continue  # not every plan caps these; a missing cap isn't a missing feature
        used = None
        if row is not None and source:
            if source[0] == "stats":
                used = _number(stats.get(source[1]))
            elif source[0] == "count":
                used = _count(source[1], source[2], api_key)
            elif source[0] == "ai_tokens":
                usage = scanova("GET", "ai-assistance/token-usage/", api_key)
                used = _number(usage.get("token_used")) if isinstance(usage, dict) else None
        limits.append(described(code, row, limit_entry(name, row, used, topups.get(code, 0))))
    features = [
        {"code": c, "name": _LABELS.get(c) or q.get("name") or c.replace("_", " ").title(),
         "description": _description(q),
         "included": bool(_number(q.get("value"))),
         **({"limit": "unlimited" if _number(q.get("value")) == -1 else _number(q.get("value"))}
            if not q.get("is_boolean") else {})}
        for c, q in rows.items()
    ]
    return {"limits": limits, "analytics_level": analytics_level(rows), "features": features}


def _description(row: dict | None) -> str:
    """The quota's own description from Scanova (Quota.description, qcg-backend QCG-21110), passed through; "" when
    the plan doesn't carry the quota or it has none."""
    return str((row or {}).get("description") or "").strip()


def described(code: str, row: dict | None, entry: dict) -> dict:
    """A limit with its machine key (`code`, never to be shown), what it unlocks and what to suggest without it."""
    status = entry.get("status")
    if status in ("not_on_plan", "used_up"):
        suggestion = _WHEN_MISSING.get(code) or (_NOT_ON_PLAN if status == "not_on_plan" else _USED_UP)
    else:
        suggestion = _WHEN_MISSING.get(code) or _NOT_ON_PLAN
    # On/off features have no numbers: limit, used and remaining are null for them, so every entry has one shape.
    return {"code": code, "limit": None, "used": None, "remaining": None, **entry,
            "description": _description(row), "when_missing": suggestion}


def get_current_plan(api_key: str = None) -> dict:
    """GET /plans/current/ — active subscription plan and billing state, with every limit the app shows (limits:
    readable name, limit, used, remaining, status), the plan's analytics level, its features by name, and
    qr_code_limits (the QR code caps with their usage from auth/stats). The raw quota rows (codenames) are replaced
    by plan.features, so nobody quotes a raw code or one of two duplicate rows."""
    if not api_key:
        return _auth_error()
    try:
        resp = requests.get(f"{_BASE}/plans/current/", headers=_headers(api_key))
        out = api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}
    if not isinstance(out, dict) or "error" in out or not isinstance(out.get("plan"), dict):
        return out
    plan = out["plan"]
    summary = plan_limits(plan, api_key)
    result = {
        **out,
        "plan": {**{k: v for k, v in plan.items() if k != "quotas"}, "features": summary["features"]},
        "limits": summary["limits"],
        "analytics_level": summary["analytics_level"],
        "sso": SSO_FEATURE,
        "limits_note": LIMITS_NOTE,
    }
    if any(c in QR_LIMIT_QUOTAS for c in _first_rows(plan)):
        stats_entries = {e["name"]: e for e in summary["limits"]}
        stats = {counter: stats_entries.get(_LABELS[code], {}).get("used") for code, (_, counter) in QR_LIMIT_QUOTAS.items()}
        result["qr_code_limits"] = qr_code_limits(plan, stats)
        result["qr_code_limits_note"] = QR_LIMITS_NOTE
    return result

"""Tools that are thin wrappers over one Scanova Management API endpoint each.

Each tool is declared once here — its descriptor text, input schema, output
schema, endpoint and handler — and registry.py, dispatcher.py, normalizer.py
and output_schemas.py read MORE_TOOLS instead of repeating it. Its safety
class (read-only / additive / destructive) stays in annotations.py, which is
authoritative for every tool.

Left out on purpose (see the docs' "Available tools" page): permanent deletes
(emptying the trash, deleting form responses, media or domains), exports and
downloads that produce a file or send an email to someone else, anything that
needs a browser or an upload (bulk generation, Slack/HubSpot connect, SSL
certificates), tracking-site API key generation (it returns a secret),
and lead lists beyond the existing tools. Changing a QR code's short URL is
update_qr_code's url_hash (it says that printed codes with the old link stop
working), not a tool of its own.
"""

import json
import re
import string
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable

from analytics import QR_COUNT_RULE, qr_code_counts
from api_response import INVALID_ID, field_error, missing_fields
from scanova_api import scanova

_ERROR = {"error": {"type": "string", "description": "Human-readable error message"}}


# ── schema helpers ─────────────────────────────────────────────────────────── #

def _input(props: dict | None = None, required: tuple = ()) -> dict:
    schema = {"type": "object", "properties": props or {}}
    if required:
        schema["required"] = list(required)
    return schema


def _list_of(item_props: dict | None = None) -> dict:
    return {"type": "object", "properties": {"data": {"type": "array", "items": {"type": "object", "properties": item_props or {}}}, **_ERROR}}


def _object(props: dict | None = None) -> dict:
    return {"type": "object", "properties": {**(props or {}), **_ERROR}}


_PAGE = {"page": {"type": "integer", "minimum": 1, "description": "Page number (default 1)"}}
_DATE = {"type": "string", "format": "date", "pattern": r"^\d{4}-\d{2}-\d{2}$"}


def _date(desc: str) -> dict:
    return {**_DATE, "description": f"{desc} (YYYY-MM-DD)"}


# qcg-backend's analytics limits (settings ANALYTICS_LIMIT_DURATION / ANALYTICS_LIMIT_QR_CODE_COUNT): past them
# analytics/qr/ answers 400 "High Volume of data…". Assistants asked for 2000-01-01 → today and failed, so every
# analytics tool says so up front. Dates the user gives are never changed here: the backend's message comes back.
ANALYTICS_MAX_DAYS = 730
ANALYTICS_MAX_QR_CODES = 200
ANALYTICS_DEFAULT_DAYS = 30
ANALYTICS_PERIOD_RULES = (
    f"Dates are YYYY-MM-DD; from_date must not be after to_date and they can be at most {ANALYTICS_MAX_DAYS} days "
    f"apart. When the user names no period, use the last {ANALYTICS_DEFAULT_DAYS} days."
)
ANALYTICS_LIMITS = (
    f"{ANALYTICS_PERIOD_RULES} At most {ANALYTICS_MAX_QR_CODES} QR codes per call. For a longer period or more "
    "QR codes, use create_analytics_report."
)


def analytics_date(desc: str) -> dict:
    """A from/to date of an analytics period, with the backend's limits in its description."""
    return {**_DATE, "description": f"{desc} (YYYY-MM-DD). At most {ANALYTICS_MAX_DAYS} days from the other end of the period."}


def _missing(a: dict, *keys: str):
    # Field-named, as the API's own validation errors are: {"qrid": ["This field is required."]}.
    return missing_fields(a, *keys)


def _templates_slim(run: Callable[[dict, str], object]) -> Callable[[dict, str], object]:
    """A template list as a choice needs it: each template's blocks and its theme's whole config made the reply
    tens of thousands of tokens (get_page_template has the full template)."""
    def slim(t: dict) -> dict:
        theme = t.get("theme") if isinstance(t.get("theme"), dict) else {}
        category = t.get("category") if isinstance(t.get("category"), dict) else {}
        raw = t.get("blocks_json")
        pages = raw.get("pages") if isinstance(raw, dict) else None
        blocks = ((pages or [{}])[0].get("data") or {}).get("blocks") if pages else raw
        return {
            "slug": t.get("slug"), "name": t.get("name"), "description": t.get("description"),
            "category": category.get("slug") or category.get("name"),
            "theme": {"id": theme.get("id"), "slug": theme.get("slug"), "name": theme.get("name")},
            "blocks": [b.get("type") for b in blocks if isinstance(b, dict)] if isinstance(blocks, list) else None,
            "tags": t.get("filter_tags"), "accent_color": t.get("accent_color"),
            "premium": t.get("is_premium"), "mine": t.get("is_system") is False,
        }

    def handler(a: dict, k: str):
        out = run(a, k)
        if isinstance(out, dict) and isinstance(out.get("results"), list):
            return {**out, "results": [slim(t) for t in out["results"] if isinstance(t, dict)]}
        if isinstance(out, list):
            return [slim(t) for t in out if isinstance(t, dict)]
        return out
    return handler


# ── the tools ──────────────────────────────────────────────────────────────── #

@dataclass(frozen=True)
class MoreTool:
    name: str
    title: str
    description: str
    group: str
    endpoint: str
    input_schema: dict
    output_schema: dict
    handler: Callable[[dict, str], object]


_SEGMENT = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _path(template: str, a: dict):
    """The endpoint path with its {placeholders} filled from the arguments — each must be one plain path segment."""
    values = {}
    for _, field, _, _ in string.Formatter().parse(template):
        if field is None:
            continue
        value = str(a.get(field, "")).strip()
        if not _SEGMENT.match(value):
            return None, field_error(field, INVALID_ID)
        values[field] = value
    return template.format(**values), None


def _get(path: str, params: Callable[[dict], dict] = lambda a: {}, required: tuple = ()):
    def run(a: dict, k: str):
        if err := _missing(a, *required):
            return err
        url, err = _path(path, a)
        return err or scanova("GET", url, k, params=params(a))
    return run


# Forms ─────────────────────────────────────────────────────────────────────── #

_FREQUENCY = {"per_response": 1, "daily": 2, "weekly": 3, "monthly": 4}
_NOTIFICATION_FIELDS = {
    "name": {"type": "string", "maxLength": 100, "description": "A name for the alert"},
    "to": {"type": "string", "maxLength": 100, "description": "Email address to notify"},
    "cc": {"type": "string", "maxLength": 100, "description": "CC email address"},
    "bcc": {"type": "string", "maxLength": 100, "description": "BCC email address"},
    "frequency": {"type": "string", "enum": list(_FREQUENCY), "description": "How often to send: every response, or a daily/weekly/monthly digest"},
    "form_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 50, "description": "Forms (form_id) whose responses trigger the alert"},
    "is_active": {"type": "boolean", "description": "Whether the alert is on"},
}


def _notification_body(a: dict) -> dict:
    body = {k: a[k] for k in ("name", "to", "cc", "bcc", "form_ids", "is_active") if k in a}
    if "frequency" in a:
        body["frequency"] = _FREQUENCY.get(a["frequency"], a["frequency"])
    return body


def _create_form_notification(a: dict, k: str):
    return _missing(a, "name", "to", "form_ids") or scanova("POST", "forms/notification/", k, body=_notification_body(a))


def _delete_form_notification(a: dict, k: str):
    """DELETE forms/notification/{id}/ (qcg-backend FormNotificationRetrieveUpdateDestroyView): 204 on success."""
    if err := _missing(a, "notification_id"):
        return err
    path, err = _path("forms/notification/{notification_id}/", a)
    return err or scanova("DELETE", path, k)


def _update_form_notification(a: dict, k: str):
    if err := _missing(a, "notification_id"):
        return err
    path, err = _path("forms/notification/{notification_id}/", a)
    if err:
        return err
    body = _notification_body(a)
    if "form_ids" not in body:
        # The API replaces the alert's forms with whatever form_ids it's sent —
        # an update without them would unlink every form. Keep the current ones.
        current = scanova("GET", path, k)
        if isinstance(current, dict) and "error" in current:
            return current
        body["form_ids"] = [f["form_id"] for f in (current or {}).get("form_list") or [] if f.get("form_id")]
    return scanova("PATCH", path, k, body=body)


# QR codes ──────────────────────────────────────────────────────────────────── #

_QRID = {"type": "string", "description": "The QR code's qrid, e.g. Q1a2b3c4d"}


def _restore_qr_codes(a: dict, k: str):
    if err := _missing(a, "qrids"):
        return err
    qrids = [q for q in a["qrids"] if isinstance(q, str) and q.strip()]
    if not qrids or any(q.strip().lower() == "all" for q in qrids):
        return {"error": "List the qrids to restore; restoring the whole trash at once isn't supported here."}
    return scanova("POST", "qr/trash/restore/", k, body={"ids": qrids})


def _update_qr_tags(a: dict, k: str):
    if err := _missing(a, "qrid"):
        return err
    tags = [t.strip() for t in a.get("tags") or [] if isinstance(t, str) and t.strip()]
    if any("," in t for t in tags):
        return {"error": "A tag can't contain a comma."}
    path, err = _path("qr/{qrid}/tags/", a)
    if err:
        return err
    saved = scanova("PATCH", path, k, body={"tags": ", ".join(tags)})
    if isinstance(saved, dict) and "error" in saved:
        return saved
    # The PATCH's answer isn't the code's tags (Scanova stores them lower-cased, and its body varies), so read the
    # code back and report the tags it really has now.
    qrid = str(a["qrid"]).strip()
    qr = scanova("GET", f"qr/{qrid}/", k)
    if not isinstance(qr, dict) or "error" in qr:
        return {"qrid": qrid, "tags": tags, "note": "The tags were saved; reading them back failed."}
    return {"qrid": qrid, "tags": _tags_of(qr)}


def _tags_of(qr: dict) -> list:
    """A QR code's tags as the API gives them: `tags_list` (qcg-backend QRCode serializer), else `tags`."""
    current = qr.get("tags_list") if isinstance(qr.get("tags_list"), list) else qr.get("tags")
    if isinstance(current, str):
        return [t.strip() for t in current.split(",") if t.strip()]
    return [t for t in current or [] if isinstance(t, str)]


def _duplicate_qr_code(a: dict, k: str):
    """Copy a QR code the way the app's Duplicate menu does (qr-duplicate-dialog.tsx → POST qr/multi/, qcg-backend
    QRCodeMultipleCopiesCreateUpdateView): one copy with the same category, content, mode and design; tags only when
    asked (the dialog's "copy tags" starts off); the source's custom domain and password come along, its lead
    capture doesn't. The copy gets its own short link. Answers with the new code's id, name and short link."""
    if err := _missing(a, "qrid"):
        return err
    path, err = _path("qr/{qrid}/", a)
    if err:
        return err
    source = scanova("GET", path, k)
    if not isinstance(source, dict) or "error" in source:
        return source
    duo = source.get("dynamic_url_object") if isinstance(source.get("dynamic_url_object"), dict) else {}
    name = (a.get("name") or "").strip() or f"{source.get('name') or 'QR Code'} (copy)"
    body = {
        "name": name,
        "number_of_copies": 1,
        "pattern_info": a.get("copy_design", True) is not False,
        "tags": bool(a.get("copy_tags")) and bool(_tags_of(source)),
        "domain": bool(duo.get("custom_domain") or duo.get("domain")),
        "password": bool(source.get("is_password_protected") or duo.get("is_password_protected")),
        "lead_list": False,
        "form": False,
        "high_accuracy_mode": False,
        "is_copy": True,
        "qrid": source.get("qrid") or str(a["qrid"]).strip(),
        "qr_type": source.get("qr_type"),
        # Never a legacy page marker on a copy (the dialog sends false; the backend clamps it too).
        "is_page": False,
        "has_qr": True,
    }
    out = scanova("POST", "qr/multi/", k, body=body)
    if not isinstance(out, list) or not out or not isinstance(out[0], dict):
        return out if isinstance(out, dict) and "error" in out else {"error": "The copy wasn't made: Scanova gave no new QR code back."}
    new = out[0]
    new_duo = new.get("dynamic_url_object") if isinstance(new.get("dynamic_url_object"), dict) else {}
    return {
        "qrid": new.get("qrid"),
        "name": new.get("name"),
        "short_url": new_duo.get("complete_url"),
        "qr_type": new.get("qr_type"),
        "qr_type_label": {"dy": "Dynamic", "st": "Static"}.get(new.get("qr_type")),
        "tags": _tags_of(new),
        "copied_from": {"qrid": body["qrid"], "name": source.get("name")},
        "copied": {"design": body["pattern_info"], "tags": body["tags"], "custom_domain": body["domain"], "password": body["password"]},
    }


def _payment_row(p: dict) -> dict:
    """One payment as list_payments gives it: the amount actually paid (Payment.amount, in Payment.currency, as the
    app's payment history shows it), not the order's list price (a ₹0 payment read as ₹500, S22)."""
    if not isinstance(p, dict):
        return p
    order = p.get("order") if isinstance(p.get("order"), dict) else {}
    plan = order.get("plan") if isinstance(order.get("plan"), dict) else {}
    pricing = order.get("pricing") if isinstance(order.get("pricing"), dict) else {}
    gateway = p.get("payment_gateway")
    return {
        "id": p.get("id"),
        "date": p.get("sale_date"),
        "amount_paid": p.get("amount"),
        "currency": p.get("currency"),
        "plan": plan.get("name"),
        "billing_period": pricing.get("name"),
        "completed": p.get("completed"),
        "payment_type": p.get("payment_type"),
        "payment_method": p.get("payment_method"),
        "gateway": gateway.get("name") if isinstance(gateway, dict) else gateway,
        "has_invoice": p.get("has_invoice"),
    }


def _list_payments(a: dict, k: str):
    out = scanova("GET", "payment/", k, params={"ordering": a.get("ordering"), "page": a.get("page")})
    if isinstance(out, dict) and isinstance(out.get("results"), list):
        return {**out, "results": [_payment_row(p) for p in out["results"]]}
    if isinstance(out, list):
        return [_payment_row(p) for p in out]
    return out


def _list_available_plans(a: dict, k: str):
    """plans/available/ with each plan's live prices (plans/{id}/pricing/: each billing period's price) and its
    features by name, so prices are quoted from Scanova, never from memory."""
    out = scanova("GET", "plans/available/", k)
    plans = out.get("results") if isinstance(out, dict) else out
    if not isinstance(plans, list):
        return out
    rows = []
    for plan in plans:
        if not isinstance(plan, dict):
            continue
        pricing = scanova("GET", f"plans/{plan.get('id')}/pricing/", k) if str(plan.get("id", "")).isdigit() else None
        prices = None
        if isinstance(pricing, dict) and isinstance(pricing.get("pricing"), list):
            prices = [
                {"period": (p.get("pricing") or {}).get("name"), "days": (p.get("pricing") or {}).get("period"), "price": p.get("price")}
                for p in pricing["pricing"] if isinstance(p, dict)
            ]
        quotas = [q for q in plan.get("quotas") or [] if isinstance(q, dict)]
        seen = set()
        features = []
        for q in quotas:
            if q.get("codename") in seen:
                continue  # the first of duplicate rows is the one that applies (billing._first_rows)
            seen.add(q.get("codename"))
            value = q.get("value")
            features.append({"name": q.get("name") or q.get("codename"), "included": bool(value),
                             **({} if q.get("is_boolean") else {"limit": "unlimited" if value == -1 else value})})
        rows.append({
            "id": plan.get("id"), "slug": plan.get("slug"), "name": plan.get("name"), "description": plan.get("description"),
            "plan_type": plan.get("plan_type"), "is_enterprise_plan": plan.get("is_enterprise_plan"),
            "prices": prices, "features": features,
        })
    return {
        "plans": rows,
        "note": (
            "prices: each billing period's price as Scanova's plan pricing stores it (null when it couldn't be read, "
            "e.g. custom Enterprise pricing). The Upgrade page shows the price in the account's own currency, so "
            "point there to buy and never quote a price that isn't listed here."
        ),
    }


_RECALL_FIELDS = {
    "gtin": {"type": "string", "pattern": r"^\d{8,14}$", "description": "The product's GTIN (8–14 digits)"},
    "batch_lot_value": {"type": "string", "maxLength": 20, "description": "The batch or lot being recalled"},
    "message": {"type": "string", "description": "What people who scan an affected product see"},
    "is_active": {"type": "boolean", "description": "Whether the recall notice is shown (default true on create)"},
}


def _create_gs1_recall(a: dict, k: str):
    body = {f: a[f] for f in _RECALL_FIELDS if f in a}
    return _missing(a, "gtin", "batch_lot_value", "message") or scanova("POST", "qr/gs1-recalls/", k, body=body)


def _update_gs1_recall(a: dict, k: str):
    body = {f: a[f] for f in _RECALL_FIELDS if f in a}
    if err := _missing(a, "recall_id"):
        return err
    if not body:
        return {"error": "Nothing to change: pass message, is_active, gtin or batch_lot_value."}
    path, err = _path("qr/gs1-recalls/{recall_id}/", a)
    return err or scanova("PATCH", path, k, body=body)


# Analytics ─────────────────────────────────────────────────────────────────── #

_OVERVIEW = ("all_time", "current_month", "last_months", "scan_dates")
_REPORT_FORMATS = ["csv", "xlsx", "xls", "pdf"]


def _analytics_overview(a: dict, k: str):
    """analytics/overview/, with its code count by QR_COUNT_RULE. The API's all_time.count_total_qr_codes counts
    dynamic codes only, so "how many codes" differed from get_account_stats and list_qr_codes (F5); it is kept as
    count_dynamic_qr_codes, and count_total_qr_codes becomes the QR Codes list's count."""
    out = scanova("GET", "analytics/overview/", k, params={"type": ",".join(a.get("sections") or _OVERVIEW)})
    all_time = out.get("all_time") if isinstance(out, dict) and "error" not in out else None
    if isinstance(all_time, dict):
        counts = qr_code_counts(k)
        if counts is not None:
            all_time = {**all_time, "count_dynamic_qr_codes": all_time.get("count_total_qr_codes"), "count_total_qr_codes": counts["qr_codes"]}
            out = {**out, "all_time": all_time, "qr_code_counts": counts}
    return out


def _create_analytics_report(a: dict, k: str):
    if err := _missing(a, "scope", "start_date", "end_date", "report_type"):
        return err
    ids = [str(i) for i in a.get("ids") or []]
    if not ids and not a.get("all"):
        return field_error("ids", "Pass the ids to report on, or all: true for every QR code in the scope.")
    body = {
        "filter_type": a["scope"],
        "filter_data": _json_list(["all"] if a.get("all") else ids),
        "start_date": a["start_date"],
        "end_date": a["end_date"],
        "report_type": a["report_type"],
        "exclude_bot_scan": bool(a.get("exclude_bot_scan", False)),
    }
    if a["report_type"] in ("analytics", "both"):
        body["analytics_format"] = a.get("analytics_format", "pdf")
    if a["report_type"] in ("scan_data", "both"):
        body["scan_format"] = a.get("scan_format", "csv")
    if a.get("save_as"):
        body.update(is_saved=True, saved_name=a["save_as"])
    return scanova("POST", "analytics/report/", k, body=body)


TOP_DEFAULT_DAYS = 30
TOP_MAX_DAYS = ANALYTICS_MAX_DAYS  # qcg-backend's ANALYTICS_LIMIT_DURATION
TOP_DEFAULT_LIMIT = 10
TOP_MAX_LIMIT = 50


def _counts(k: str) -> dict:
    """{"qr_code_counts": …} by analytics.QR_COUNT_RULE, or {} when the counts can't be read."""
    counts = qr_code_counts(k)
    return {"qr_code_counts": counts} if counts is not None else {}


def _qr_health(a: dict, k: str):
    """qr/health/, with its total by QR_COUNT_RULE: the health check's own totalQrs leaves some codes out, so it
    disagreed with get_account_stats and list_qr_codes. Its own number stays as summary.qrsChecked."""
    out = scanova("GET", "qr/health/", k)
    if not isinstance(out, dict) or out.get("error") is not None:
        return out
    counts = _counts(k)
    summary = out.get("summary")
    if counts and isinstance(summary, dict):
        out = {**out, "summary": {**summary, "qrsChecked": summary.get("totalQrs"), "totalQrs": counts["qr_code_counts"]["qr_codes"]}}
    return {**out, **counts}


def _top_qr_codes_by_scans(a: dict, k: str, today: date | None = None):
    """
    The account's QR codes ranked by scans in a period, ranked and cut here.

    Asking get_qr_analytics this needed every qrid in the account (list_qr_codes, 20 a page) and failed past 200 codes.
    This is the request the dashboard's own "top performers" makes: every QR code (all=true) with no 200-code cap
    (overview=true), type=qr only. The backend answers [name, scans] rows sorted by scans plus a name → qrid map;
    only the top `limit` go back, so the reply stays small however big the account is.
    """
    if a.get("from_date") or a.get("to_date"):
        if err := _missing(a, "from_date", "to_date"):
            return err
        start, end = a["from_date"], a["to_date"]
    else:
        days = int(TOP_DEFAULT_DAYS if a.get("days") is None else a["days"])
        if not 1 <= days <= TOP_MAX_DAYS:
            return field_error("days", f"Must be between 1 and {TOP_MAX_DAYS}.")
        end_day = today or date.today()
        start, end = (end_day - timedelta(days=days - 1)).isoformat(), end_day.isoformat()
    limit = max(1, min(int(a.get("limit") or TOP_DEFAULT_LIMIT), TOP_MAX_LIMIT))
    params = {"type": "qr", "from": start, "to": end, "all": "true", "overview": "true"}
    if a.get("exclude_bot_scan"):
        params["exclude_bot_scan"] = "true"
    out = scanova("POST", "analytics/qr/", k, params=params, body={"q": [], "filter_by": "qrid"})
    if not isinstance(out, dict) or out.get("error") is not None:
        return out
    if not isinstance(out.get("qr"), list):
        # Plans without advanced analytics get the total only (the backend turns every type into `count`).
        return {
            "from_date": start, "to_date": end, "total_scans": out.get("count"), "top": [],
            "note": "This plan's analytics give the account's total scans only, not scans per QR code.",
        }
    meta = out.get("qr_meta") if isinstance(out.get("qr_meta"), dict) else {}
    rows = [r for r in out["qr"] if isinstance(r, list) and len(r) >= 2 and isinstance(r[1], (int, float))]
    rows.sort(key=lambda r: r[1], reverse=True)
    # The map is by name: when two QR codes share one, it can't say which qrid a row is, so neither gets one.
    shared = {n for n, c in Counter(r[0] for r in rows).items() if c > 1}
    top = []
    for rank, (name, scans, *_) in enumerate((r for r in rows if r[1] > 0), start=1):
        if rank > limit:
            break
        info = meta.get(name) if isinstance(meta.get(name), dict) and name not in shared else {}
        top.append({"rank": rank, "qrid": info.get("qrid"), "name": name, "scans": int(scans), "category": info.get("category")})
    return {
        "from_date": start,
        "to_date": end,
        "total_scans": int(sum(r[1] for r in rows)),
        "qr_codes_counted": len(rows),
        "qr_codes_with_scans": sum(1 for r in rows if r[1] > 0),
        "top": top,
        **_counts(k),
    }


def _json_list(items: list) -> str:
    return json.dumps(items)


# Team ──────────────────────────────────────────────────────────────────────── #

def _resend_invitation(a: dict, k: str):
    if err := _missing(a, "user_id"):
        return err
    path, err = _path("multi-users/{user_id}/resend-invitation/", a)
    return err or scanova("POST", path, k)


def _set_active(active: bool):
    """Deactivate or reactivate a team member: the app's own PATCH multi-users/{id}/ {"is_active"} (qcg-backend
    multi_users MultiUserSerializer). The backend decides who may (MultiUserCanEdit): an account owner or admin."""
    def run(a: dict, k: str):
        if err := _missing(a, "user_id"):
            return err
        path, err = _path("multi-users/{user_id}/", a)
        return err or scanova("PATCH", path, k, body={"is_active": active})
    return run


MORE_TOOLS: list[MoreTool] = [
    # ── Forms ──
    MoreTool(
        "list_form_responses", "List form responses", (
            "List the responses a form has collected, newest first: each with its answers, when it came in "
            "and which QR code it came from. Filter by date range, QR code or a search term; paged."
        ), "Forms", "forms/{form_id}/responses/",
        _input({
            "form_id": {"type": "string", "description": "The form's form_id"},
            "created_from": _date("Only responses on or after this date"),
            "created_till": _date("Only responses on or before this date"),
            "qr_code_id": {"type": "string", "description": "Only responses that came through this QR code"},
            "search": {"type": "string", "description": "Search the answers and QR code name"},
            "ordering": {"type": "string", "enum": ["-created", "created"], "description": "Newest first (default) or oldest first"},
            "page_size": {"type": "integer", "minimum": 1, "maximum": 200, "description": "Responses per page (default 20)"},
            **_PAGE,
        }, ("form_id",)),
        _list_of({"id": {"type": "string"}, "created": {"type": "string"}, "qr_code_id": {"type": "string"}, "qr_code_name": {"type": "string"}, "data": {}}),
        _get("forms/{form_id}/responses/", lambda a: {p: a.get(p) for p in ("created_from", "created_till", "qr_code_id", "search", "ordering", "page", "page_size")}, ("form_id",)),
    ),
    MoreTool(
        "get_form_analytics", "Get form analytics", (
            "A form's performance: total responses and skips (with the change against the previous period), "
            "responses and skips by date, and responses by source QR code."
        ), "Forms", "forms/{form_id}/analytics/",
        _input({"form_id": {"type": "string", "description": "The form's form_id"}, "from": _date("Start of the period"), "to": _date("End of the period")}, ("form_id",)),
        _object({"entries_count": {"type": "object"}, "responses": {}, "skips": {}, "responses_by_source": {}}),
        _get("forms/{form_id}/analytics/", lambda a: {"from": a.get("from"), "to": a.get("to")}, ("form_id",)),
    ),
    MoreTool(
        "get_form_question_analytics", "Get per-question form analytics", (
            "How each question of a form was answered, in the form's order: how many responses answered it "
            "(and the rate), and for choice, rating and scale questions how often each answer was given. "
            "Filter by date range or source QR code."
        ), "Forms", "forms/{form_id}/analytics/questions/",
        _input({
            "form_id": {"type": "string", "description": "The form's form_id"},
            "from": _date("Start of the period"),
            "to": _date("End of the period"),
            "qr_code_id": {"type": "string", "description": "Only responses that came through this QR code"},
        }, ("form_id",)),
        _list_of({
            "question": {"type": "string"}, "type": {"type": "string"},
            "answered": {"type": "integer"}, "response_rate": {"type": "number"},
            "distribution": {"type": "array", "items": {"type": "object", "properties": {"label": {"type": "string"}, "count": {"type": "integer"}}}},
        }),
        _get("forms/{form_id}/analytics/questions/", lambda a: {"from": a.get("from"), "to": a.get("to"), "qr_code_id": a.get("qr_code_id")}, ("form_id",)),
    ),
    MoreTool(
        "list_form_templates", "List form templates",
        "List ready-made form templates (name, description and their blocks), to start a new form from with create_form.",
        "Forms", "forms/template/", _input(),
        _list_of({"id": {"type": "integer"}, "name": {"type": "string"}, "slug": {"type": "string"}, "description": {"type": "string"}, "blocks_json": {}}),
        _get("forms/template/"),
    ),
    MoreTool(
        "list_form_notifications", "List form alerts",
        "List the email alerts set up for new form responses: who they go to, how often, which forms, and whether each is on.",
        "Forms", "forms/notification/", _input(),
        _list_of({"id": {"type": "integer"}, "name": {"type": "string"}, "to": {"type": "string"}, "frequency_display": {"type": "string"}, "form_list": {"type": "array"}, "is_active": {"type": "boolean"}}),
        _get("forms/notification/"),
    ),
    MoreTool(
        "create_form_notification", "Create a form alert", (
            "Email someone when forms get new responses — for every response, or as a daily, weekly or monthly digest. "
            "The address receives the respondents' answers, so only use one the account owner has asked for."
        ), "Forms", "forms/notification/",
        _input({**_NOTIFICATION_FIELDS}, ("name", "to", "form_ids")),
        _object({"id": {"type": "integer"}, "name": {"type": "string"}, "to": {"type": "string"}, "frequency_display": {"type": "string"}, "form_list": {"type": "array"}, "is_active": {"type": "boolean"}}),
        _create_form_notification,
    ),
    MoreTool(
        "update_form_notification", "Update a form alert", (
            "Change a form alert: its recipient, frequency or forms, or switch it on or off. "
            "Only the fields you pass change; its forms are kept unless you pass form_ids."
        ), "Forms", "forms/notification/{notification_id}/",
        _input({"notification_id": {"type": "integer", "description": "The alert's id (from list_form_notifications)"}, **_NOTIFICATION_FIELDS}, ("notification_id",)),
        _object({"id": {"type": "integer"}, "name": {"type": "string"}, "to": {"type": "string"}, "frequency_display": {"type": "string"}, "form_list": {"type": "array"}, "is_active": {"type": "boolean"}}),
        _update_form_notification,
    ),
    MoreTool(
        "delete_form_notification", "Delete a form alert", (
            "Delete a form alert for good: its recipient stops getting emails about new responses. "
            "To pause it instead, use update_form_notification with is_active false."
        ), "Forms", "forms/notification/{notification_id}/",
        _input({"notification_id": {"type": "integer", "description": "The alert's id (from list_form_notifications)"}}, ("notification_id",)),
        _object({"success": {"type": "boolean"}}),
        _delete_form_notification,
    ),
    # ── QR codes ──
    MoreTool(
        "list_trashed_qr_codes", "List deleted QR codes",
        "List QR codes in the trash (deleted but restorable), with when each was deleted and its scan count. Search by name; paged.",
        "QR codes", "qr/trash/",
        _input({"search": {"type": "string", "description": "Search by name"}, "ordering": {"type": "string", "enum": ["-created", "created", "name", "-name"], "description": "Sort order: newest first (-created), oldest first (created), or by name (name, -name)"}, **_PAGE}),
        _list_of({"qrid": {"type": "string"}, "name": {"type": "string"}, "deleted": {"type": "string"}, "scan_count": {"type": "integer"}}),
        _get("qr/trash/", lambda a: {"search": a.get("search"), "ordering": a.get("ordering"), "page": a.get("page")}),
    ),
    MoreTool(
        "restore_qr_codes", "Restore deleted QR codes",
        "Restore QR codes from the trash so they work again. Counts against the plan's QR code limits; restoring more than the plan allows fails.",
        "QR codes", "qr/trash/restore/",
        _input({"qrids": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 100, "description": "qrids to restore (from list_trashed_qr_codes)"}}, ("qrids",)),
        _object({"success": {"type": "boolean"}}),
        _restore_qr_codes,
    ),
    MoreTool(
        "get_qr_health", "Check QR code health", (
            "The account's QR code health check: problems that stop codes working as intended — e.g. inactive or "
            "expired codes, broken destinations, forms or custom domains that need attention. summary.totalQrs is "
            "the account's code count (qr_code_counts); summary.qrsChecked how many codes the check looked at. "
            + QR_COUNT_RULE
        ), "QR codes", "qr/health/", _input(), _object({"summary": {"type": "object"}, "issues": {"type": "array"}, "qr_code_counts": {"type": "object"}}), _qr_health,
    ),
    MoreTool(
        "update_qr_tags", "Set a QR code's tags",
        "Replace a QR code's tags with the ones given (an empty list removes them all). Tags that don't exist yet are created.",
        "QR codes", "qr/{qrid}/tags/",
        _input({"qrid": _QRID, "tags": {"type": "array", "items": {"type": "string", "maxLength": 50}, "maxItems": 20, "description": "The complete set of tags"}}, ("qrid", "tags")),
        _object({"qrid": {"type": "string"}, "tags": {"type": "array", "items": {"type": "string"}}, "note": {"type": "string"}}),
        _update_qr_tags,
    ),
    MoreTool(
        "duplicate_qr_code", "Duplicate a QR code", (
            "Make a copy of a QR code, as the app's Duplicate menu does: same type, content, mode (Dynamic/Static) and "
            "design, with its own new short link, under a new name (default \"<name> (copy)\"). Tags are copied only "
            "with copy_tags. Use this for \"copy X as Y\", never a new code built by hand. Answers with the new "
            "code's qrid, name and short_url."
        ), "QR codes", "qr/multi/",
        _input({
            "qrid": {**_QRID, "description": "The QR code to copy: its qrid"},
            "name": {"type": "string", "maxLength": 250, "description": "The copy's name (default: the original's name + \" (copy)\")"},
            "copy_design": {"type": "boolean", "description": "Copy the design too (default true)"},
            "copy_tags": {"type": "boolean", "description": "Copy the original's tags too (default false, as in the app)"},
        }, ("qrid",)),
        _object({
            "qrid": {"type": "string"}, "name": {"type": "string"}, "short_url": {"type": ["string", "null"]},
            "qr_type": {"type": "string"}, "qr_type_label": {"type": ["string", "null"]},
            "tags": {"type": "array", "items": {"type": "string"}}, "copied_from": {"type": "object"}, "copied": {"type": "object"},
        }),
        _duplicate_qr_code,
    ),
    MoreTool(
        "list_gs1_recalls", "List GS1 recall notices",
        "List the account's GS1 batch/lot recall notices: which GTIN and batch, the message shown to people who scan an affected product, and whether each is active.",
        "QR codes", "qr/gs1-recalls/", _input({**_PAGE}),
        _list_of({"id": {"type": "integer"}, "gtin": {"type": "string"}, "batch_lot_value": {"type": "string"}, "message": {"type": "string"}, "is_active": {"type": "boolean"}}),
        _get("qr/gs1-recalls/", lambda a: {"page": a.get("page")}),
    ),
    MoreTool(
        "create_gs1_recall", "Create a GS1 recall notice",
        "Recall a product batch: everyone who scans a GS1 QR code for this GTIN and batch/lot sees the message instead.",
        "QR codes", "qr/gs1-recalls/", _input({**_RECALL_FIELDS}, ("gtin", "batch_lot_value", "message")),
        _object({"id": {"type": "integer"}, "gtin": {"type": "string"}, "batch_lot_value": {"type": "string"}, "message": {"type": "string"}, "is_active": {"type": "boolean"}}),
        _create_gs1_recall,
    ),
    MoreTool(
        "update_gs1_recall", "Update a GS1 recall notice",
        "Change a recall notice's message, or set is_active false once the recall is over (its history is kept).",
        "QR codes", "qr/gs1-recalls/{recall_id}/",
        _input({"recall_id": {"type": "integer", "description": "The notice's id (from list_gs1_recalls)"}, **_RECALL_FIELDS}, ("recall_id",)),
        _object({"id": {"type": "integer"}, "gtin": {"type": "string"}, "batch_lot_value": {"type": "string"}, "message": {"type": "string"}, "is_active": {"type": "boolean"}}),
        _update_gs1_recall,
    ),
    # ── Analytics ──
    MoreTool(
        "get_analytics_overview", "Get the scan overview",
        (
            "The account's scan overview: all-time totals, this month, the last months, and scans by date. "
            "With all_time, qr_code_counts and all_time.count_total_qr_codes give the number of QR codes. "
            + QR_COUNT_RULE
            + " all_time.count_dynamic_qr_codes is the dynamic codes alone."
        ),
        "Analytics", "analytics/overview/",
        _input({"sections": {"type": "array", "items": {"type": "string", "enum": list(_OVERVIEW)}, "description": "Which sections (default: all)"}}),
        _object({"all_time": {}, "current_month": {}, "last_months": {}, "scan_dates": {}, "qr_code_counts": {"type": "object"}}),
        _analytics_overview,
    ),
    MoreTool(
        "top_qr_codes_by_scans", "Top QR codes by scans", (
            "The account's QR codes with the most scans in a period, most first: each one's qrid, name, scans and "
            "category, plus the period's total. Use it for \"which of my QR codes got the most scans\" — it covers "
            "every QR code in the account in one call. Default: the last 30 days, top 10. "
            f"{ANALYTICS_PERIOD_RULES} For a longer period, use create_analytics_report."
            " qr_codes_counted is how many codes the scan breakdown covers; for how many QR codes the account has, "
            "quote qr_code_counts. " + QR_COUNT_RULE
        ), "Analytics", "analytics/qr/",
        _input({
            "days": {"type": "integer", "minimum": 1, "maximum": TOP_MAX_DAYS, "description": f"The last N days, today included (default {TOP_DEFAULT_DAYS})"},
            "from_date": analytics_date("Start of the period, instead of days; not after to_date"),
            "to_date": analytics_date("End of the period, instead of days"),
            "limit": {"type": "integer", "minimum": 1, "maximum": TOP_MAX_LIMIT, "description": f"How many to return (default {TOP_DEFAULT_LIMIT})"},
            "exclude_bot_scan": {"type": "boolean", "description": "Leave out scans from bots"},
        }),
        _object({
            "from_date": {"type": "string"}, "to_date": {"type": "string"},
            "total_scans": {"type": ["integer", "null"]}, "qr_codes_counted": {"type": "integer"}, "qr_codes_with_scans": {"type": "integer"},
            "top": {"type": "array", "items": {"type": "object", "properties": {
                "rank": {"type": "integer"}, "qrid": {"type": ["string", "null"]}, "name": {"type": "string"},
                "scans": {"type": "integer"}, "category": {"type": ["string", "null"]},
            }}},
            "note": {"type": "string"}, "qr_code_counts": {"type": "object"},
        }),
        _top_qr_codes_by_scans,
    ),
    MoreTool(
        "list_analytics_reports", "List analytics reports",
        "List the scan-analytics reports that have been generated: their scope, dates, status, and a download link once complete.",
        "Analytics", "analytics/report/", _input({**_PAGE}),
        _list_of({"id": {"type": "integer"}, "status": {"type": "string"}, "start_date": {"type": "string"}, "end_date": {"type": "string"}, "report_file": {"type": "string"}, "saved_name": {"type": "string"}}),
        _get("analytics/report/", lambda a: {"page": a.get("page")}),
    ),
    MoreTool(
        "create_analytics_report", "Generate an analytics report", (
            "Generate a scan-analytics report for some QR codes, tags or folders over a date range. It's built in the "
            "background and emailed to the person who asked; list_analytics_reports shows its status and link. "
            f"Use it for periods longer than {ANALYTICS_MAX_DAYS} days or more than {ANALYTICS_MAX_QR_CODES} QR codes, "
            "which get_qr_analytics refuses. Dates are YYYY-MM-DD and start_date must not be after end_date; when the "
            f"user names no period, use the last {ANALYTICS_DEFAULT_DAYS} days."
        ), "Analytics", "analytics/report/",
        _input({
            "scope": {"type": "string", "enum": ["qrcode", "tag", "folder"], "description": "What `ids` are: QR codes (qrids), tags or folders"},
            "ids": {"type": "array", "items": {"type": ["string", "integer"]}, "maxItems": 500, "description": "The QR codes, tags or folders to report on"},
            "all": {"type": "boolean", "description": "Every QR code, instead of `ids`"},
            "start_date": _date("Start of the period; not after end_date"),
            "end_date": _date("End of the period"),
            "report_type": {"type": "string", "enum": ["analytics", "scan_data", "both"], "description": "Summary analytics, raw scan data, or both"},
            "analytics_format": {"type": "string", "enum": _REPORT_FORMATS, "description": "File format for the analytics part (default pdf)"},
            "scan_format": {"type": "string", "enum": _REPORT_FORMATS, "description": "File format for the scan data (default csv)"},
            "exclude_bot_scan": {"type": "boolean", "description": "Leave out scans from bots"},
            "save_as": {"type": "string", "maxLength": 100, "description": "Save it under this name to run again later"},
        }, ("scope", "start_date", "end_date", "report_type")),
        _object({"message": {"type": "string"}}),
        _create_analytics_report,
    ),
    # ── Plan & billing ──
    MoreTool(
        "list_available_plans", "List available plans",
        "List the plans the account can move to, live from Scanova: each plan's name, its prices per billing period "
        "and its features and limits by name. Quote plan names and prices only from this, never from memory.",
        "Account & billing", "plans/available/", _input(),
        _object({"plans": {"type": "array", "items": {"type": "object"}}, "note": {"type": "string"}}),
        _list_available_plans,
    ),
    MoreTool(
        "get_downgrade_impact", "Check a downgrade's impact",
        "Before moving to a smaller plan: which of the account's QR codes, users, domains and other resources exceed that plan and would block or be affected by the change.",
        "Account & billing", "plans/downgrade-impact/",
        _input({"target_plan": {"type": "string", "description": "The plan's slug (from list_available_plans)"}}, ("target_plan",)),
        _object(), _get("plans/downgrade-impact/", lambda a: {"target_plan": a.get("target_plan")}, ("target_plan",)),
    ),
    MoreTool(
        "list_payments", "List payments",
        "The account's payment history: for each payment the amount actually paid with its currency (amount_paid, "
        "currency — a ₹0 payment is 0, whatever the plan's price), date, plan, billing period and status.",
        "Account & billing", "payment/",
        _input({"ordering": {"type": "string", "enum": ["-sale_date", "sale_date", "-amount", "amount"], "description": "Sort order: newest first (-sale_date), oldest first (sale_date), or by amount (-amount largest first)"}, **_PAGE}),
        _list_of({"id": {}, "date": {"type": ["string", "null"]}, "amount_paid": {}, "currency": {"type": ["string", "null"]}, "plan": {"type": ["string", "null"]}}),
        _list_payments,
    ),
    MoreTool(
        "list_orders", "List orders",
        "The account's orders (plan purchases, renewals and top-ups) and their status.",
        "Account & billing", "payment/orders/", _input({**_PAGE}), _list_of(),
        _get("payment/orders/", lambda a: {"page": a.get("page")}),
    ),
    MoreTool(
        "list_quota_topups", "List quota top-ups",
        "Extra quota bought on top of the plan (e.g. more QR codes or scans) and when each runs out.",
        "Account & billing", "plans/quota-topups/", _input(), _list_of(), _get("plans/quota-topups/"),
    ),
    # ── Team & activity ──
    MoreTool(
        "resend_user_invitation", "Resend an invitation",
        "Send a team member's invitation email again, for someone who hasn't accepted yet.",
        "Team", "multi-users/{user_id}/resend-invitation/",
        _input({"user_id": {"type": "integer", "description": "The member's id (from list_users)"}}, ("user_id",)),
        _object({"message": {"type": "string"}}), _resend_invitation,
    ),
    MoreTool(
        "deactivate_user", "Deactivate a team member",
        "Switch off a team member's access: they can't sign in until reactivated; their QR codes and data stay. "
        "Only an account owner or admin can (the account's own rules).",
        "Team", "multi-users/{user_id}/",
        _input({"user_id": {"type": "integer", "description": "The member's id (from list_users)"}}, ("user_id",)),
        _object({"is_active": {"type": "boolean"}}), _set_active(False),
    ),
    MoreTool(
        "reactivate_user", "Reactivate a team member",
        "Switch a deactivated team member's access back on, with the role they had. Only an account owner or admin can.",
        "Team", "multi-users/{user_id}/",
        _input({"user_id": {"type": "integer", "description": "The member's id (from list_users)"}}, ("user_id",)),
        _object({"is_active": {"type": "boolean"}}), _set_active(True),
    ),
    MoreTool(
        "get_activity_feed", "Get the activity feed",
        "What happened in the account: who created, changed or deleted what, and when. Filter by event type, team member or date; paged.",
        "Team", "user-logs/activity-feed/",
        _input({
            "event_types": {"type": "array", "items": {"type": "string"}, "description": "Only these event types"},
            "actor_user": {"type": "integer", "description": "Only this team member's actions (user id)"},
            "occurred_from": _date("Only activity on or after this date"),
            "occurred_till": _date("Only activity on or before this date"),
            "search": {"type": "string", "description": "Search by what was changed"},
            **_PAGE,
        }),
        _list_of(),
        _get("user-logs/activity-feed/", lambda a: {
            "event_type": ",".join(a.get("event_types") or []) or None,
            "actor_user": a.get("actor_user"), "occurred_from": a.get("occurred_from"), "occurred_till": a.get("occurred_till"),
            "search": a.get("search"), "page": a.get("page"),
        }),
    ),
    MoreTool(
        "get_activity_summary", "Get the activity summary",
        "Counts of the account's activity over a period, for a quick picture of who did what.",
        "Team", "user-logs/activity-summary/", _input({"from": _date("Start of the period"), "to": _date("End of the period")}), _object(),
        _get("user-logs/activity-summary/", lambda a: {"from": a.get("from"), "to": a.get("to")}),
    ),
    # ── Workspace resources ──
    MoreTool(
        "get_custom_domain", "Get a custom domain",
        "One custom domain's details: its DNS (TXT/CNAME) verification, SSL status and whether it's the default.",
        "Custom domains", "custom-domain/{domain_id}/",
        _input({"domain_id": {"type": "integer", "description": "The domain's id (from list_custom_domains)"}}, ("domain_id",)),
        _object({"id": {"type": "integer"}, "domain": {"type": "string"}, "is_default": {"type": "boolean"}}),
        _get("custom-domain/{domain_id}/", required=("domain_id",)),
    ),
    MoreTool(
        "list_bulk_operations", "List bulk operations",
        "List the account's bulk operations (bulk QR code generation and updates): what each did, its status and results.",
        "Bulk operations", "bulk-operation/", _input({**_PAGE}), _list_of(),
        _get("bulk-operation/", lambda a: {"page": a.get("page")}),
    ),
    MoreTool(
        "get_bulk_operation_stats", "Get bulk operation stats",
        "Totals across the account's bulk operations.",
        "Bulk operations", "bulk-operation/stats/", _input(), _object(), _get("bulk-operation/stats/"),
    ),
    MoreTool(
        "list_media", "List media files",
        "List files in the account's media library (images, PDFs, videos…), e.g. to pick a logo or a document for a QR code. Filter by type or whether it's in use.",
        "Media", "media/",
        _input({
            "file_type": {"type": "string", "description": "Only files of this kind, e.g. image, pdf, video, audio"},
            "in_use": {"type": "boolean", "description": "Only files used (or not used) by a QR code"},
            "search": {"type": "string", "description": "Search by file name"},
            **_PAGE,
        }),
        _list_of(), _get("media/", lambda a: {"file_type": a.get("file_type"), "in_use": a.get("in_use"), "search": a.get("search"), "page": a.get("page")}),
    ),
    MoreTool(
        "get_integrations_overview", "Get integrations overview",
        "Which integrations the account has connected (webhooks, Zapier, Slack, HubSpot, Google Analytics…) and their state.",
        "Integrations", "webhook/overview/", _input(), _object(), _get("webhook/overview/"),
    ),
    MoreTool(
        "list_webhooks", "List webhooks",
        "List the account's webhooks: where each sends events, for which forms or QR codes, and whether it's on.",
        "Integrations", "webhook/", _input({"search": {"type": "string", "description": "Search webhooks by name or URL"}, **_PAGE}), _list_of(),
        _get("webhook/", lambda a: {"search": a.get("search"), "page": a.get("page")}),
    ),
    MoreTool(
        "list_tracking_sites", "List conversion tracking sites",
        "List the websites set up for conversion tracking (what visitors do after scanning), with their domains.",
        "Conversion tracking", "web-tracking/sites/", _input({**_PAGE}), _list_of(),
        _get("web-tracking/sites/", lambda a: {"page": a.get("page")}),
    ),
    MoreTool(
        "list_tracking_funnels", "List conversion funnels",
        "List a tracking site's conversion funnels: the steps from scan to conversion.",
        "Conversion tracking", "web-tracking/sites/{site_id}/funnels/",
        _input({"site_id": {"type": "integer", "description": "The site's id (from list_tracking_sites)"}}, ("site_id",)),
        _list_of(), _get("web-tracking/sites/{site_id}/funnels/", required=("site_id",)),
    ),
    MoreTool(
        "list_page_templates", "List landing page templates",
        "List landing page templates for QR codes that open a page — Scanova's own, or only the account's saved ones. Filter by category or search.",
        "Landing pages", "page-template/",
        _input({
            "mine": {"type": "boolean", "description": "Only the account's own saved templates"},
            "category": {"type": "string", "description": "Only templates in this category"},
            "search": {"type": "string", "description": "Search templates by name"},
            **_PAGE,
        }),
        _list_of(), _templates_slim(_get("page-template/", lambda a: {"mine": "true" if a.get("mine") else None, "category": a.get("category"), "search": a.get("search"), "page": a.get("page")})),
    ),
]

# Landing pages (create, change, preview, publish) live in page_tools.py; it
# needs MoreTool and the helpers above, so it's imported once they exist.
from mcp_http.page_tools import PAGE_TOOLS  # noqa: E402

MORE_TOOLS += PAGE_TOOLS

# AI Studio pages (whole-page HTML, saved as AI Studio versions) live in ai_page_tools.py.
from mcp_http.ai_page_tools import AI_PAGE_TOOLS  # noqa: E402

MORE_TOOLS += AI_PAGE_TOOLS

# Several codes as one ZIP through the app's bulk download job (bulk_download_tools.py).
from mcp_http.bulk_download_tools import BULK_DOWNLOAD_TOOLS  # noqa: E402

MORE_TOOLS += BULK_DOWNLOAD_TOOLS

MORE_TOOLS_BY_NAME: dict[str, MoreTool] = {t.name: t for t in MORE_TOOLS}

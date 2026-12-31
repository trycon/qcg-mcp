"""QR code categories as the caller's account sees them (GET qr/category/), cached briefly per API key.

Which categories can be Static or Dynamic is data, not code: qcg-backend's QRCategory.allowed_qr_types per category
row ("st" Static only, "dy" Dynamic only, "bt" both), which its create serializer enforces ("This category only
supports Static QR codes."). create_qr_code checks a request against the same live data before calling the API, so
the assistant gets a clear answer instead of a failed Save (F56). When the list can't be read, nothing is checked
here and the API decides.
"""

import hashlib
import time

from api_response import field_error
from qrcode import PAGE_BUILDER_CATEGORIES, QR_CATEGORY_FIELDS
from scanova_api import scanova

CACHE_TTL_S = 300
_cache: dict[str, tuple[float, list[dict]]] = {}

QR_TYPE_LABELS = {"st": "Static", "dy": "Dynamic"}
# allowed_qr_types → the qr_type values a create may use.
ALLOWED_TYPES = {"st": ("st",), "dy": ("dy",), "bt": ("st", "dy")}
ALLOWED_LABELS = {"st": "Static only", "dy": "Dynamic only", "bt": "Static or Dynamic"}


# What the app itself offers per type (qcg-frontend-next qr/quick/_type-logic.ts canBeDynamic / showTypeSelector /
# defaultQrType), which wins over a category row that says otherwise: the database row is editable data and on QA
# offered Static for App Deep Link (A6) while the app never does. Keyed by slug, lower-cased.
# GS1 (A5): Scova makes it Dynamic only (a Scanova-hosted resolver); it is created in the app anyway.
APP_QR_TYPE_RULES = {
    "url": "bt", "map": "bt",
    "phonenumber": "st", "email": "st", "sms": "st", "text": "st", "wifi": "st", "calendar": "st", "vcard": "st",
    "appstore": "dy", "appdeeplink": "dy", "gs1": "dy",
}


def app_qr_types(slug, live) -> str | None:
    """A category's allowed_qr_types as the app applies it: the app's rule for the type, else the live row's."""
    return APP_QR_TYPE_RULES.get(str(slug or "").lower(), live)


def with_app_qr_types(out):
    """get_qr_categories' answer with each category's allowed_qr_types set by app_qr_types and a readable
    allowed_modes ("Dynamic only"), so whoever drafts a code offers only the modes the type has."""
    def fix(c):
        if not isinstance(c, dict) or "slug" not in c:
            return c
        allowed = app_qr_types(c.get("slug"), c.get("allowed_qr_types"))
        return {**c, "allowed_qr_types": allowed, "allowed_modes": ALLOWED_LABELS.get(allowed, c.get("allowed_qr_types_display"))}

    if isinstance(out, list):
        return [fix(c) for c in out]
    if isinstance(out, dict) and "error" not in out:
        return {k: [fix(c) for c in v] if isinstance(v, list) else v for k, v in out.items()}
    return out


def _fetch(api_key: str):
    """The raw category list, as GET qr/category/ answers it."""
    return scanova("GET", "qr/category/", api_key, params={"view_type": "all"})


def _rows(out) -> list[dict] | None:
    """Every category in the answer, once: {id, name, slug, allowed_qr_types}. Signed in, the API groups them under
    headings ({"All": [...]}, or Favorites / Other); a bare list is read as one group."""
    if isinstance(out, list):
        groups = [out]
    elif isinstance(out, dict) and "error" not in out:
        groups = [v for v in out.values() if isinstance(v, list)]
    else:
        return None
    rows: dict[int, dict] = {}
    for group in groups:
        for c in group:
            if isinstance(c, dict) and isinstance(c.get("id"), int):
                row = {k: c.get(k) for k in ("id", "name", "slug", "allowed_qr_types")}
                row["allowed_qr_types"] = app_qr_types(row["slug"], row["allowed_qr_types"])
                rows.setdefault(c["id"], row)
    return list(rows.values()) or None


def live_categories(api_key: str | None) -> list[dict] | None:
    """The account's categories (cached CACHE_TTL_S per key); None when they can't be read."""
    if not api_key:
        return None
    key = hashlib.sha256(api_key.encode()).hexdigest()
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and hit[0] > now:
        return hit[1]
    rows = _rows(_fetch(api_key))
    if rows is not None:
        _cache[key] = (now + CACHE_TTL_S, rows)
    return rows


def _match(rows, value: str) -> dict | None:
    v = value.strip().lower()
    return next((r for r in rows if v in (str(r.get("slug") or "").lower(), str(r.get("name") or "").lower())), None)


def category_name(category_id, api_key: str | None = None) -> str | None:
    """A category's name by id: the account's list if it's at hand, else this server's reference."""
    try:
        cid = int(category_id)
    except (TypeError, ValueError):
        return None
    row = next((r for r in live_categories(api_key) or [] if r["id"] == cid), None)
    if row and row.get("name"):
        return row["name"]
    return QR_CATEGORY_FIELDS.get(cid, {}).get("name")


def resolve_category(value, api_key: str | None):
    """(id, live row) for a category given by id, slug or name ("sms", "Calendar"). id is None when a name matches
    nothing; the row is None when the account's list isn't available or doesn't hold the category."""
    rows = live_categories(api_key) or []
    try:
        cid = int(value)
    except (TypeError, ValueError):
        cid = None
    if cid is not None:
        return cid, next((r for r in rows if r["id"] == cid), None)
    if not isinstance(value, str) or not value.strip():
        return None, None
    row = _match(rows, value)
    if row:
        return row["id"], row
    known = _match([{"id": k, **v} for k, v in QR_CATEGORY_FIELDS.items()], value)
    return (known["id"], None) if known else (None, None)


def qr_type_error(row: dict, qr_type) -> dict | None:
    """The field error for a qr_type this category doesn't allow; None when it's allowed (or the rule is unknown)."""
    allowed = ALLOWED_TYPES.get(row.get("allowed_qr_types"))
    if not allowed or not qr_type or qr_type in allowed:
        return None
    only = QR_TYPE_LABELS[allowed[0]]
    name = row.get("name") or "This category"
    asked = QR_TYPE_LABELS.get(qr_type, qr_type)
    return field_error(
        "qr_type",
        f"{name} QR codes can only be {only}, not {asked}: make it {only} (qr_type \"{allowed[0]}\"). "
        f"Don't offer {asked} for this type.",
    )


def check_qr_type(category, qr_type, api_key: str | None) -> dict | None:
    """The field error for a qr_type the category doesn't allow (validate_qr_info's check, the same rule
    create_qr_code applies); None when it's allowed or can't be told."""
    if not qr_type or category in (None, ""):
        return None
    cid, row = resolve_category(category, api_key)
    if row is None and cid in QR_CATEGORY_FIELDS:
        known = QR_CATEGORY_FIELDS[cid]
        rule = APP_QR_TYPE_RULES.get(known["slug"].lower())
        row = {"name": known["name"], "allowed_qr_types": rule} if rule else None
    return qr_type_error(row, qr_type) if row else None


def prepare_create(params: dict, api_key: str | None):
    """(params ready for POST qr/, error or None). The category may be given by name or slug and becomes its id; a
    missing qr_type is filled in when the category allows only one; a qr_type the category doesn't allow is refused
    with the rule (never silently changed)."""
    if params.get("category") in (None, ""):
        return params, None
    cid, row = resolve_category(params["category"], api_key)
    if cid is None:
        if live_categories(api_key) is None:
            return params, field_error(
                "category",
                f"Couldn't look up the id of category {params['category']!r} right now: give its id from get_qr_categories.",
            )
        return params, field_error(
            "category",
            f"Unknown QR code category: {params['category']!r}. Call get_qr_categories to see the account's categories.",
        )
    params = {**params, "category": cid}
    if cid in PAGE_BUILDER_CATEGORIES or row is None:
        return params, None
    allowed = ALLOWED_TYPES.get(row.get("allowed_qr_types"))
    if not params.get("qr_type") and allowed and len(allowed) == 1:
        return {**params, "qr_type": allowed[0]}, None
    return params, qr_type_error(row, params.get("qr_type"))

"""Readable labels next to the raw values in QR code results (F20/F68).

Assistants and the cards built from tool results showed "Category 1", "dy"/"st" and ISO timestamps. Each QR code
object gets plain-language fields beside the raw ones; the raw ids and codes stay for follow-up calls:

  category_id, category_name   the category's id and name (the API sends the category as an object or an id)
  qr_type_label                "Dynamic" / "Static"
  status_label                 "Draft" / "Active" / "Inactive"
  <field>_display              a timestamp as "24 Dec 2026, 14:05 UTC" (created, modified, published_at,
                               draft_saved_at, activate_on, expire_on)
"""

from datetime import datetime

from qrcode import QR_CATEGORY_FIELDS

QR_RESULT_TOOLS = frozenset({
    "create_qr_code", "list_qr_codes", "retrieve_qr_code", "update_qr_code", "activate_qr_code", "deactivate_qr_code",
})
QR_TYPE_LABELS = {"dy": "Dynamic", "st": "Static"}
DATE_FIELDS = ("created", "modified", "published_at", "draft_saved_at", "activate_on", "expire_on")


def human_date(value) -> str | None:
    """An ISO 8601 timestamp as "24 Dec 2026, 14:05 UTC" (or "UTC+05:30"); a bare date as "24 Dec 2026"."""
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if len(value) <= 10:
        return dt.strftime("%-d %b %Y")
    text = dt.strftime("%-d %b %Y, %H:%M")
    offset = dt.utcoffset()
    if offset is None:
        return text
    minutes = int(offset.total_seconds() // 60)
    if minutes == 0:
        return f"{text} UTC"
    sign = "+" if minutes > 0 else "-"
    return f"{text} UTC{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def _category(value) -> tuple:
    if isinstance(value, dict):
        return value.get("id"), value.get("name")
    try:
        cid = int(value)
    except (TypeError, ValueError):
        return None, None
    return cid, QR_CATEGORY_FIELDS.get(cid, {}).get("name")


def readable_qr(obj):
    """`obj` with the readable fields added (anything that isn't a QR code object comes back unchanged)."""
    if not isinstance(obj, dict) or "qrid" not in obj:
        return obj
    out = dict(obj)
    if "category" in obj:
        cid, name = _category(obj["category"])
        out["category_id"], out["category_name"] = cid, name
    if obj.get("qr_type") in QR_TYPE_LABELS:
        out["qr_type_label"] = QR_TYPE_LABELS[obj["qr_type"]]
    if obj.get("is_currently_draft"):
        out["status_label"] = "Draft"
    elif isinstance(obj.get("is_active"), bool):
        out["status_label"] = "Active" if obj["is_active"] else "Inactive"
    for field in DATE_FIELDS:
        shown = human_date(obj.get(field))
        if shown:
            out[f"{field}_display"] = shown
    return out

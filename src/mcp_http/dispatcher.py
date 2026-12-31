"""Route MCP tool calls to Scanova API functions."""

import json
import re
from datetime import date, timedelta

import docs_client
from api_response import INVALID_ID, REQUIRED, error_text, field_error, missing_fields
from config import APP_BASE_URL
from design import (
    DESIGN_OPTIONS,
    apply_design,
    build_pattern_info,
    design_differences,
    design_summary,
    extract_design_args,
    frame_problem,
    logo_problem,
)
from scanova_api import scanova
from url_check import info_url_problem, url_problem_error
from design_checks import check_design, data_uri, render, summary, verify_scans
from domains import list_custom_domains
from mcp_http.more_tools import ANALYTICS_DEFAULT_DAYS, MORE_TOOLS
from mcp_http.schemas import UPDATE_QR_PARAMS_SCHEMA
from analytics import draft_count, get_account_scan_breakdown, get_account_stats, get_qr_analytics
from billing import get_current_plan
from folders import (
    create_folder,
    delete_folder,
    list_folders,
    move_qr_codes_to_folder,
    unassign_qr_codes_from_folder,
    update_folder,
)
from forms import build_form_blocks, create_form, delete_form, list_forms, retrieve_form, update_form
from leads import delete_lead_list, list_lead_lists, retrieve_lead_list, update_lead_list
from qrcode import (
    PAGE_BUILDER_CATEGORIES,
    activate_qr_code,
    attach_form_to_qr,
    attach_lead_list_to_qr,
    create_qr_code,
    deactivate_qr_code,
    delete_qr_code,
    detach_form_from_qr,
    detach_lead_list_from_qr,
    download_qr_code,
    get_qr_categories,
    get_qr_category_fields,
    list_qr_codes,
    retrieve_qr_code,
    update_qr_code,
    use_create_page,
    validate_qr_info,
)
from qr_categories import check_qr_type, prepare_create, resolve_category, with_app_qr_types
from tags import list_tags
from users import (
    add_user,
    create_custom_role,
    get_user,
    list_user_roles,
    list_users,
    remove_user,
    update_user_role,
)


_DESIGN_KEYS = {
    "pattern", "start_color", "end_color", "gradient_style", "dot_scale",
    "background_color", "eye_shape", "eye_inner_color", "eye_outer_color",
    "frame_id", "frame_primary_color", "frame_secondary_color",
    "frame_text_color", "frame_bg_color", "frame_category",
    "frame_text", "frame_text_placement", "frame_text_font", "frame_text_size",
    "shape_id", "shape_stroke_color", "shape_bg_color", "shape_pattern_color",
    "shape_stroke_width", "shape_margin", "error_correction", "logo_url", "padding",
}


def _encoded_content(qr: dict) -> str:
    """What the QR image encodes: a dynamic code's short URL (as the backend encodes it), else its URL."""
    duo = qr.get("dynamic_url_object") or {}
    if duo.get("complete_url"):
        url = duo["complete_url"]
        return url if "?" in url else f"{url}?qr=1"
    info = qr.get("info")
    try:
        data = (json.loads(info) if isinstance(info, str) else info or {}).get("data", {})
    except (json.JSONDecodeError, AttributeError):
        data = {}
    return data.get("url") or "https://scnv.io/preview"


def _merged_design(arguments: dict, api_key: str) -> tuple:
    """
    The design after applying the caller's changes over the QR code's current
    one (when a qrid is given), and the content its image encodes.
    Returns (pattern_info dict, content, error dict or None).
    """
    qrid = arguments.get("qrid")
    existing_design_args: dict = {}
    content = arguments.get("content")
    if qrid:
        existing_qr = retrieve_qr_code(qrid, api_key=api_key)
        if not isinstance(existing_qr, dict) or existing_qr.get("error"):
            return None, None, existing_qr if isinstance(existing_qr, dict) else {"error": "QR code not found"}
        pi_str = existing_qr.get("pattern_info")
        if pi_str:
            try:
                existing_design_args = extract_design_args(json.loads(pi_str))
            except (json.JSONDecodeError, TypeError):
                pass
        content = content or _encoded_content(existing_qr)
    user_args = {k: v for k, v in arguments.items() if k in _DESIGN_KEYS and v is not None}
    # Another frame than the current one starts from that frame's own text: the old frame's text (e.g. "Our
    # Website") used to stay on the new frame.
    if ("frame_id" in user_args or "frame_category" in user_args) and "frame_text" not in user_args and (
        user_args.get("frame_id", existing_design_args.get("frame_id")) != existing_design_args.get("frame_id")
        or user_args.get("frame_category", existing_design_args.get("frame_category")) != existing_design_args.get("frame_category")
    ):
        existing_design_args = {k: v for k, v in existing_design_args.items() if k not in ("frame_text", "frame_text_size")}
    merged = {**existing_design_args, **user_args}
    problem = design_problem(merged, user_args)
    if problem:
        return None, None, problem
    pattern_info = json.loads(build_pattern_info(**merged))
    return pattern_info, content or "https://scnv.io/preview", None


def design_problem(merged: dict, asked: dict) -> dict | None:
    """A field error for a design Scanova would refuse or show differently from what was asked: a frame id the
    frame category doesn't have, text on a frame without text, a logo link its design schema rejects."""
    # Only a frame the caller touched is checked: a code's current frame was accepted when it was saved.
    asked_frame = any(k in asked for k in ("frame_id", "frame_category", "frame_text"))
    frame = frame_problem(merged.get("frame_id"), merged.get("frame_category"), asked.get("frame_text")) if asked_frame else None
    if frame:
        return field_error("frame_text" if asked.get("frame_text") and "no text" in frame else "frame_id", frame)
    logo = logo_problem(asked.get("logo_url"))
    return field_error("logo_url", logo) if logo else None


def _design_report(pattern_info: dict, content: str, render_image: bool, fmt: str = "png") -> dict:
    """Checks, a scan test and (optionally) the rendered image, for a design."""
    checks = check_design(pattern_info)
    image = None
    png = None
    if render_image or fmt == "png":
        try:
            png = render(content, pattern_info, "png", 400)
        except Exception:
            png = None
    scan = verify_scans(content, pattern_info, png) if png else {"scannable": None, "message": "Couldn't render the design for a scan test just now."}
    if render_image:
        if fmt == "svg":
            try:
                image = data_uri(render(content, pattern_info, "svg", 400), "svg")
            except Exception:
                image = None
        elif png:
            image = data_uri(png, "png")
    report = {"checks": checks, "scan": scan, "summary": summary(checks, scan)}
    if image:
        report["image"] = image
    return report


def _preview_qr_design_handler(arguments: dict, api_key: str) -> dict:
    """
    A design, checked and (optionally) rendered — never saved. With a qrid,
    changes apply over that code's current design; for a code that doesn't
    exist yet, pass `content` (what it will encode). An app that renders QR
    designs itself can pass render: false and draw `pattern_info` locally.
    """
    if not arguments.get("qrid") and not arguments.get("content"):
        return {"error": "give a qrid (an existing QR code) or content (what a new one will encode)"}
    if arguments.get("qrid") and not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    pattern_info, content, error = _merged_design(arguments, api_key)
    if error:
        return error
    render_image = arguments.get("render", True) is not False
    report = _design_report(pattern_info, content, render_image, arguments.get("format", "png"))
    return {"preview": True, "saved": False, "content": content, "pattern_info": pattern_info, **report}


def _set_qr_design_handler(arguments: dict, api_key: str) -> dict:
    """
    Build pattern_info from friendly params then PATCH the QR code.
    Fetches the existing design first so only the specified fields are changed —
    all other design settings (eye shape, pattern, colors, frame, etc.) are preserved.
    Refuses a design that fails the scan-safety checks or the scan test unless
    accept_risk is true.
    """
    qrid = arguments.get("qrid")
    if not qrid:
        return field_error("qrid", REQUIRED)
    pattern_info, content, error = _merged_design(arguments, api_key)
    if error:
        return error
    report = _design_report(pattern_info, content, render_image=False)
    if not report["summary"]["safe"] and arguments.get("accept_risk") is not True:
        problems = [c["message"] for c in report["checks"] if c["level"] == "fail"]
        if report["scan"].get("scannable") is False:
            problems.append(report["scan"]["message"])
        return {
            "error": "Not saved: this design may not scan. " + " ".join(problems) + " Change it, or set accept_risk to save anyway.",
            "checks": report["checks"],
            "scan": report["scan"],
        }
    result = apply_design(qrid, json.dumps(pattern_info), api_key)
    if not isinstance(result, dict) or result.get("error"):
        return _with_message(result, "The design wasn't saved")
    # Report the design the code really has now (read back), not the one asked for: Scova said "Done" while the
    # code showed another frame (A13).
    saved = _saved_design(qrid, api_key)
    asked = design_summary(pattern_info)
    out = {**result, "design_checks": report["summary"], "scan": report["scan"], "saved_design": saved}
    differences = design_differences(asked, saved)
    if differences:
        out["not_applied"] = differences
    return out


_QRID_SEGMENT = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _valid_qrid(qrid) -> bool:
    """A qrid that is safe to put in a request path: one plain segment (as more_tools._SEGMENT)."""
    return isinstance(qrid, str) and bool(_QRID_SEGMENT.match(qrid.strip())) and qrid == qrid.strip()


def _saved_design(qrid: str, api_key: str) -> dict | None:
    """The design a QR code has now, read back from Scanova (design_summary), or None if it can't be read."""
    if not _valid_qrid(qrid):
        return None
    qr = retrieve_qr_code(qrid, api_key=api_key)
    if not isinstance(qr, dict) or qr.get("error"):
        return None
    return design_summary(qr.get("pattern_info"))


def _with_message(result, lead: str):
    """A failed write with `message`: the API's own reason in one readable sentence (never a bare "failed")."""
    if not isinstance(result, dict):
        return {"error": f"{lead}: Scanova gave no answer."}
    reason = error_text(result.get("error", result))
    return {**result, "message": f"{lead}: {reason}" if reason else f"{lead}."}


def _create_form_handler(arguments: dict, api_key: str) -> dict:
    """create_form from title + questions (built into Scanova's form blocks), or from raw `data` blocks."""
    data = arguments.get("data")
    if not data:
        data, err = build_form_blocks(
            arguments.get("title") or arguments.get("name"),
            arguments.get("questions") or [],
            description=arguments.get("description"),
            submit_label=arguments.get("submit_label"),
            thank_you=arguments.get("thank_you"),
        )
        if err:
            # build_form_blocks' messages are about the title or one of the questions.
            return field_error("title" if err.startswith("title") else "questions", err)
    return create_form(
        name=arguments.get("name"),
        data=data,
        qr_id=arguments.get("qr_id"),
        theme_id=arguments.get("theme_id"),
        theme_overrides=arguments.get("theme_overrides"),
        api_key=api_key,
    )


def _list_custom_domains_handler(arguments: dict, api_key: str) -> dict:
    return list_custom_domains(api_key=api_key)


# QR category IDs whose `info` shape is a page-builder-style nested/typed
# section array (Custom Page, Document, Wedding, Social Media, Audio,
# Product, Event), an unsupported array-of-files shape (Image), is entirely
# undocumented (Feedback, Real Estate, Link Page, GS1), has conflicting/
# unverified documentation (Restaurant, 25 and 44 — Scanova's own docs
# disagree on whether its info is a flat object or a page-builder array),
# or was explicitly deemed out of scope for this form (Business Card, 24;
# Coupon, 17 — its info shape is unconfirmed, two sources in Scanova's own
# frontend codebase disagree) — see QR_CATEGORY_FIELDS in qrcode.py for the
# per-category detail. Rather than let a freehand-constructed payload fail
# with a confusing API validation error, these are blocked here: the page
# categories create_page makes (qrcode.PAGE_BUILDER_CATEGORIES: 9, 13, 14, 15,
# 16, 17, 18, 20, 24, 25, 26, 27, 44) point to create_page; the rest to the app.
# Image (19) is made here from its uploaded files ({"type": "image", "data":
# [{url, name}]}); Link Page (28) and GS1 (31) stay in the app (undocumented).
CATEGORIES_REQUIRING_SCANOVA_APP = {28, 31}


def _create_qr_code_handler(arguments: dict, api_key: str) -> dict:
    """
    Wraps create_qr_code so a failed attempt echoes back what was submitted
    (as `attempted_params`) — the UI form is only shown on failure (see
    ui_response.py:CONDITIONAL_UI_RULES), and needs this to pre-fill itself
    instead of the user re-typing everything from scratch.
    """
    attempted = arguments.get("params") or {}
    # Categories made only in the app are turned away first, so their mode rule never reads as something to fix.
    early_id, _ = resolve_category(attempted.get("category"), api_key) if attempted.get("category") not in (None, "") else (None, None)
    if early_id in CATEGORIES_REQUIRING_SCANOVA_APP:
        return {
            "error": (
                "This QR code category needs to be created via the Scanova application — "
                f"visit {APP_BASE_URL} to create it there."
            ),
            "attempted_params": attempted,
        }
    # The category by name/slug becomes its id, and qr_type is checked against the category's allowed types
    # (live, qr_categories) before the API is called (F56/F57).
    params, error = prepare_create(attempted, api_key)
    if error:
        return {**error, "message": error_text(error), "attempted_params": attempted}
    category_id = params.get("category")
    if category_id in PAGE_BUILDER_CATEGORIES:
        return {
            "error": use_create_page(category_id),
            "use_tool": "create_page",
            "page_category": PAGE_BUILDER_CATEGORIES[category_id],
            "attempted_params": attempted,
        }
    if category_id in CATEGORIES_REQUIRING_SCANOVA_APP:
        return {
            "error": (
                "This QR code category needs to be created via the Scanova application — "
                f"visit {APP_BASE_URL} to create it there."
            ),
            "attempted_params": attempted,
        }
    # A broken link is never fixed silently (E2): it comes back with a suggestion to confirm with the user.
    problem = info_url_problem(params.get("info"))
    if problem:
        return {**url_problem_error(problem), "attempted_params": attempted}

    params, design_error = _create_design(params, arguments)
    if design_error:
        return {**design_error, "message": error_text(design_error), "attempted_params": attempted}

    result = create_qr_code(params, api_key=api_key)
    if isinstance(result, dict) and not result.get("qrid"):
        return {**_with_message(result, "The QR code wasn't created"), "attempted_params": attempted}
    if isinstance(result, dict):
        result = {**result, **_created_outcome(result, params, api_key)}
    return result


# Design fields create_qr_code takes inside params.design, or (as set_qr_design takes them) next to the other params.
def _create_design(params: dict, arguments: dict):
    """(params ready to send, error): params.design (and any design field given at the params' top level) built into
    pattern_info with build_pattern_info, checked as set_qr_design checks a design, and taken out of the params."""
    design = params.get("design") if isinstance(params.get("design"), dict) else {}
    design = {**{k: v for k, v in params.items() if k in _DESIGN_KEYS and v is not None},
              **{k: v for k, v in design.items() if k in _DESIGN_KEYS and v is not None}}
    clean = {k: v for k, v in params.items() if k not in _DESIGN_KEYS and k not in ("design", "accept_risk")}
    if not design:
        return clean, None
    if "frame_id" in design and "frame_category" not in design:
        design["frame_category"] = "url"
    problem = design_problem(design, design)
    if problem:
        return clean, problem
    pattern_info = json.loads(build_pattern_info(**design))
    checks = check_design(pattern_info)
    failed = [c["message"] for c in checks if c.get("level") == "fail"]
    accept = params.get("accept_risk") is True or arguments.get("accept_risk") is True
    if failed and not accept:
        return clean, {
            "error": {"design": ["Not created: this design may not scan. " + " ".join(failed)
                                 + " Change it, or set accept_risk to create it anyway."]},
            "status_code": 400,
            "checks": checks,
        }
    return {**clean, "pattern_info": pattern_info}, None


def _created_outcome(created: dict, params: dict, api_key: str) -> dict:
    """What the new code really has, read back (F4/F5: Scova said "static and tagged" for codes saved Dynamic and
    untagged): its mode, tags, short link and design, plus `not_applied` for anything asked for that isn't there."""
    qrid = created.get("qrid")
    # The qrid comes from Scanova's answer, but it still goes into a path: read back only a plain segment.
    qr = retrieve_qr_code(qrid, api_key=api_key) if _valid_qrid(qrid) else None
    qr = qr if isinstance(qr, dict) and not qr.get("error") else created
    duo = qr.get("dynamic_url_object") if isinstance(qr.get("dynamic_url_object"), dict) else {}
    tags = qr.get("tags_list") if isinstance(qr.get("tags_list"), list) else []
    saved = {
        "qr_type": qr.get("qr_type"),
        "qr_type_label": {"dy": "Dynamic", "st": "Static"}.get(qr.get("qr_type")),
        "tags": tags,
        "short_url": duo.get("complete_url"),
        "url_hash": duo.get("url_hash"),
        "design": design_summary(qr.get("pattern_info")),
    }
    missing = []
    if params.get("qr_type") and qr.get("qr_type") and params["qr_type"] != qr["qr_type"]:
        missing.append(f"mode: asked {params['qr_type']}, saved {qr['qr_type']}")
    asked_tags = [t.strip().lower() for t in str(params.get("tags") or "").split(",") if t.strip()]
    lost = [t for t in asked_tags if t not in [str(x).lower() for x in tags]]
    if lost:
        missing.append("tags not saved: " + ", ".join(lost))
    if params.get("url_hash") and duo.get("url_hash") != params["url_hash"]:
        missing.append(f"short link: asked {params['url_hash']}, saved {duo.get('url_hash')}")
    if params.get("pattern_info"):
        missing += design_differences(design_summary(params["pattern_info"]) or {}, saved["design"])
    return {"saved": saved, **({"not_applied": missing} if missing else {})}


def _open_qr_code_creation_form_handler(arguments: dict) -> dict:
    """No API call — just tells the widget what (if anything) to pre-fill."""
    return {
        "mode": "blank",
        "prefill": {
            "name": arguments.get("name"),
            "category": arguments.get("category"),
            "qr_type": arguments.get("qr_type"),
        },
    }


LIST_QR_CODES_MAX_LIMIT = 20


def _list_qr_params(arguments: dict) -> dict | None:
    qr_params = {}
    if arguments.get("page"):
        qr_params["page"] = arguments["page"]
    if arguments.get("limit"):
        # Scanova API's qr/ list endpoint expects "page_size", not "limit" —
        # https://docs.scanova.io/api-reference/management-api/qr/list
        # Enforced here (not just the schema's "maximum") so a client that
        # ignores the input schema can't request more than one page's worth
        # in a single call — it must paginate via "page" instead.
        qr_params["page_size"] = min(arguments["limit"], LIST_QR_CODES_MAX_LIMIT)
    if arguments.get("search"):
        qr_params["search"] = arguments["search"]
    if arguments.get("is_page") is not None:
        qr_params["is_page"] = arguments["is_page"]
    # F5: the API's own list filters (qcg-backend QRCodeFilter): qr_type is its `type`.
    if arguments.get("qr_type"):
        qr_params["type"] = arguments["qr_type"]
    for key in ("status", "category", "folder"):
        if arguments.get(key) not in (None, ""):
            qr_params[key] = arguments[key]
    return qr_params or None


def _list_qr_codes_handler(arguments: dict, api_key: str):
    """A page of the list; its `count` includes drafts, as the app's QR Codes list does, and `drafts` says how many
    of the matching codes are drafts (analytics.QR_COUNT_RULE)."""
    params = _list_qr_params(arguments)
    out = list_qr_codes(params, api_key=api_key)
    # With a status filter the drafts split would count drafts outside it (draft_count sets its own status).
    if isinstance(out, dict) and isinstance(out.get("count"), int) and not (params or {}).get("status"):
        filters = {k: v for k, v in (params or {}).items() if k not in ("page", "page_size")}
        drafts = draft_count(api_key, filters)
        if drafts is not None:
            out = {**out, "drafts": drafts, "published": out["count"] - drafts}
    return out


def _update_qr_fields(arguments: dict) -> dict:
    """The fields update_qr_code changes: `params`, plus any of them given next to qrid instead (a confirm card
    sends {"qrid", "name"}). A field inside `params` wins."""
    top = {k: v for k, v in arguments.items() if k in UPDATE_QR_PARAMS_SCHEMA["properties"]}
    params = arguments.get("params")
    return {**top, **(params if isinstance(params, dict) else {})}


_URL_HASH_WARNING = (
    "The short link changed: every printed or shared copy of this QR code with the old link ({old}) no longer works "
    "and must be reprinted."
)


def _update_qr_code_handler(arguments: dict, api_key: str):
    """update_qr_code: the fields PATCHed on the code, and a new short link (url_hash) through the app's own short-URL
    endpoint (PATCH qr/{qrid}/url-hash/), whose answer says that printed codes with the old link stop working. A
    broken Website URL is refused with the suggested fix, never rewritten."""
    qrid = arguments.get("qrid")
    # qrid goes into request paths (qr/{qrid}/, qr/{qrid}/url-hash/): one plain path segment only.
    if qrid and not _valid_qrid(qrid):
        return field_error("qrid", INVALID_ID)
    fields = _update_qr_fields(arguments)
    url_hash = fields.pop("url_hash", None)
    problem = info_url_problem(fields.get("info")) if "info" in fields else None
    if problem:
        return url_problem_error(problem)
    if url_hash in (None, ""):
        result = update_qr_code(qrid, fields, api_key=api_key)
        if isinstance(result, dict) and result.get("error"):
            return _with_message(result, "The QR code wasn't updated")
        return result
    result = None
    if fields:
        result = update_qr_code(qrid, fields, api_key=api_key)
        if not isinstance(result, dict) or result.get("error"):
            return _with_message(result, "The QR code wasn't updated")
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    if not qrid:
        return field_error("qrid", REQUIRED)
    before = retrieve_qr_code(qrid, api_key=api_key)
    # Never change a short link on a code that couldn't be read (not found, no access, Scanova down).
    if not isinstance(before, dict) or before.get("error"):
        failed = _with_message(before, "The short link wasn't changed: the QR code couldn't be read")
        return {**failed, "updated": result} if result is not None else failed
    duo = before.get("dynamic_url_object")
    if not isinstance(duo, dict):
        return field_error("url_hash", "Only Dynamic QR codes have a short link to change; this one is Static.")
    old = (duo or {}).get("complete_url") or (duo or {}).get("url_hash")
    changed = scanova("PATCH", f"qr/{qrid}/url-hash/", api_key, body={"url_hash": str(url_hash).strip()})
    if not isinstance(changed, dict) or changed.get("error"):
        failed = _with_message(changed, "The short link wasn't changed")
        return {**failed, "updated": result} if result is not None else failed
    short_link = {
        "url_hash": changed.get("url_hash"),
        "short_url": changed.get("complete_url"),
        "old_short_url": old,
        "warning": changed.get("warning") or _URL_HASH_WARNING.format(old=old or "the old link"),
    }
    return {**(result or {"qrid": qrid}), "short_link": short_link}


def _validate_qr_info_handler(arguments: dict, api_key: str):
    """validate_qr_info, plus what the API's check leaves out: a mode the type doesn't allow (qr_type), and a broken
    Website URL (url_problem: the link as given and a suggested fix, never applied)."""
    error = check_qr_type(arguments.get("category"), arguments.get("qr_type"), api_key)
    if error:
        return {**error, "valid": False, "message": error_text(error)}
    problem = info_url_problem(arguments.get("info"))
    if problem:
        return {**url_problem_error(problem), "valid": False}
    return validate_qr_info(category=arguments.get("category"), info=arguments.get("info"), api_key=api_key)


def _create_folder_handler(arguments: dict, api_key: str):
    """create_folder, then (with qr_code_ids) the codes moved in through the same bulk_move call
    move_qr_codes_to_folder makes. Reports the codes really moved and the ones that weren't, with the reason: a move
    is never claimed that Scanova didn't confirm."""
    folder = create_folder(name=arguments["name"], folder_type=arguments["folder_type"], api_key=api_key)
    ids = [str(i).strip() for i in arguments.get("qr_code_ids") or [] if str(i).strip()]
    if not ids or not isinstance(folder, dict) or folder.get("error") or folder.get("id") is None:
        return folder
    out = {**folder, "folder": {"id": folder.get("id"), "name": folder.get("name")}}
    moved_all = move_qr_codes_to_folder(folder_id=folder["id"], qr_code_ids=ids, api_key=api_key)
    if isinstance(moved_all, dict) and not moved_all.get("error"):
        return {**out, "moved": ids, "failed": []}
    # One bad code fails the whole call: move the rest one by one, so the good ones still go in and each failure
    # carries its own reason.
    moved, failed = [], []
    for qrid in ids:
        one = move_qr_codes_to_folder(folder_id=folder["id"], qr_code_ids=[qrid], api_key=api_key)
        if isinstance(one, dict) and not one.get("error"):
            moved.append(qrid)
        else:
            failed.append({"qrid": qrid, "reason": error_text(one.get("error", one) if isinstance(one, dict) else one)
                           or "Scanova didn't move it."})
    return {**out, "moved": moved, "failed": failed}


def _list_tags_params(arguments: dict) -> dict:
    params = {}
    if arguments.get("name"):
        params["name"] = arguments["name"]
    if arguments.get("page"):
        params["page"] = arguments["page"]
    if arguments.get("page_size"):
        params["page_size"] = arguments["page_size"]
    return params


def _analytics_period(arguments: dict, today: date | None = None) -> dict:
    """from_date/to_date for an analytics call: as given, or the last 30 days (to_date today) for a missing one.

    Only a missing date is filled in (a call without them used to fail outright); a given date is never moved, so a
    period the API refuses comes back with its own message.
    """
    to_date = arguments.get("to_date") or (today or date.today()).isoformat()
    from_date = arguments.get("from_date")
    if not from_date:
        try:
            end = date.fromisoformat(to_date)
        except ValueError:
            end = today or date.today()  # the API reports the bad to_date itself
        from_date = (end - timedelta(days=ANALYTICS_DEFAULT_DAYS - 1)).isoformat()
    return {"from_date": from_date, "to_date": to_date}


# Dispatch table: tool_name -> callable(arguments, api_key) -> result
_DISPATCH = {
    # ------------------------------------------------------------------ #
    # Docs MCP Bridge (api_key unused — public docs server)
    # ------------------------------------------------------------------ #
    "probe_docs_mcp": lambda a, k: docs_client.probe(),
    "query_docs": lambda a, k: (
        docs_client.search(a["query"]) if a.get("mode") == "search"
        else docs_client.filesystem(a["query"])
    ),
    # ------------------------------------------------------------------ #
    # QR Code Creation & Validation
    # ------------------------------------------------------------------ #
    # The modes each type really allows: the app's rules over the category rows (qr_categories.APP_QR_TYPE_RULES).
    "get_qr_categories": lambda a, k: with_app_qr_types(get_qr_categories(
        view_type=a.get("view_type", "all"), api_key=k
    )),
    "get_qr_category_fields": lambda a, k: get_qr_category_fields(a.get("category"), api_key=k),
    "validate_qr_info": lambda a, k: _validate_qr_info_handler(a, k),
    "create_qr_code": lambda a, k: _create_qr_code_handler(a, k),
    "open_qr_code_creation_form": lambda a, k: _open_qr_code_creation_form_handler(a),
    # ------------------------------------------------------------------ #
    # QR Code Design
    # ------------------------------------------------------------------ #
    "get_qr_design_options": lambda a, k: DESIGN_OPTIONS,
    "set_qr_design": lambda a, k: _set_qr_design_handler(a, k),
    "preview_qr_design": lambda a, k: _preview_qr_design_handler(a, k),
    "list_custom_domains": lambda a, k: _list_custom_domains_handler(a, k),
    # ------------------------------------------------------------------ #
    # QR Code Lifecycle & Retrieval
    # ------------------------------------------------------------------ #
    "list_qr_codes": lambda a, k: _list_qr_codes_handler(a, k),
    "retrieve_qr_code": lambda a, k: retrieve_qr_code(a.get("qrid"), api_key=k),
    "update_qr_code": lambda a, k: _update_qr_code_handler(a, k),
    "activate_qr_code": lambda a, k: activate_qr_code(a.get("qrid"), api_key=k),
    "deactivate_qr_code": lambda a, k: deactivate_qr_code(a.get("qrid"), api_key=k),
    "delete_qr_code": lambda a, k: delete_qr_code(a.get("qrid"), api_key=k),
    # ------------------------------------------------------------------ #
    # QR Code Export & Download
    # ------------------------------------------------------------------ #
    "download_qr_code": lambda a, k: download_qr_code(a.get("qrid"), a.get("params"), api_key=k),
    # download_qr_printable removed for now (2026-08-21) — not registered.
    # ------------------------------------------------------------------ #
    # Organization: Folders
    # ------------------------------------------------------------------ #
    "create_folder": lambda a, k: _create_folder_handler(a, k),
    "list_folders": lambda a, k: list_folders(
        folder_type=a["folder_type"], api_key=k
    ),
    "update_folder": lambda a, k: update_folder(
        folder_id=a["folder_id"], name=a["name"], api_key=k
    ),
    "delete_folder": lambda a, k: delete_folder(
        folder_id=a["folder_id"],
        move_to_uncategorized=a.get("move_to_uncategorized", True),
        delete_permanently=a.get("delete_permanently", False),
        api_key=k,
    ),
    "move_qr_codes_to_folder": lambda a, k: move_qr_codes_to_folder(
        folder_id=a["folder_id"],
        qr_code_ids=a["qr_code_ids"],
        from_folder_id=a.get("from_folder_id"),
        api_key=k,
    ),
    "unassign_qr_codes_from_folder": lambda a, k: unassign_qr_codes_from_folder(
        folder_id=a["folder_id"], qr_code_ids=a["qr_code_ids"], api_key=k
    ),
    # ------------------------------------------------------------------ #
    # Organization: Tags
    # ------------------------------------------------------------------ #
    "list_tags": lambda a, k: list_tags(**_list_tags_params(a), api_key=k),
    # ------------------------------------------------------------------ #
    # Forms
    # ------------------------------------------------------------------ #
    "list_forms": lambda a, k: list_forms(is_active=a.get("is_active"), api_key=k),
    "retrieve_form": lambda a, k: retrieve_form(form_id=a["form_id"], api_key=k),
    "create_form": lambda a, k: _create_form_handler(a, k),
    "update_form": lambda a, k: update_form(
        form_id=a["form_id"],
        name=a.get("name"),
        is_active=a.get("is_active"),
        api_key=k,
    ),
    "delete_form": lambda a, k: delete_form(form_id=a["form_id"], api_key=k),
    "attach_form_to_qr": lambda a, k: attach_form_to_qr(
        qrid=a.get("qrid"), form_id=a.get("form_id"), api_key=k
    ),
    "detach_form_from_qr": lambda a, k: detach_form_from_qr(a.get("qrid"), api_key=k),
    # ------------------------------------------------------------------ #
    # Lead Lists (legacy — superseded by Forms)
    # ------------------------------------------------------------------ #
    "list_lead_lists": lambda a, k: list_lead_lists(is_active=a.get("is_active"), api_key=k),
    "retrieve_lead_list": lambda a, k: retrieve_lead_list(
        lead_list_id=a["lead_list_id"], api_key=k
    ),
    "update_lead_list": lambda a, k: update_lead_list(
        lead_list_id=a["lead_list_id"],
        name=a.get("name"),
        is_active=a.get("is_active"),
        api_key=k,
    ),
    "delete_lead_list": lambda a, k: delete_lead_list(
        lead_list_id=a["lead_list_id"], api_key=k
    ),
    "attach_lead_list_to_qr": lambda a, k: attach_lead_list_to_qr(
        qrid=a.get("qrid"), lead_list_id=a.get("lead_list_id"), api_key=k
    ),
    "detach_lead_list_from_qr": lambda a, k: detach_lead_list_from_qr(a.get("qrid"), api_key=k),
    # ------------------------------------------------------------------ #
    # Analytics & Reporting
    # ------------------------------------------------------------------ #
    "get_account_stats": lambda a, k: get_account_stats(
        fields=a.get("fields"), api_key=k
    ),
    "get_qr_analytics": lambda a, k: missing_fields(a, "filter_by", "q", "types") or get_qr_analytics(
        filter_by=a["filter_by"],
        q=a["q"],
        types=a["types"],
        **_analytics_period(a),
        exclude_bot_scan=a.get("exclude_bot_scan", False),
        api_key=k,
    ),
    "get_account_scan_breakdown": lambda a, k: missing_fields(a, "types") or get_account_scan_breakdown(
        types=a["types"],
        **_analytics_period(a),
        exclude_bot_scan=a.get("exclude_bot_scan", False),
        api_key=k,
    ),
    # export_analytics / export_raw_scans removed for now (2026-08-24) — not
    # registered as tools, but the underlying analytics.py functions are
    # left in place for an easy re-enable later.
    # ------------------------------------------------------------------ #
    # Account & Billing
    # ------------------------------------------------------------------ #
    "get_current_plan": lambda a, k: get_current_plan(api_key=k),
    # ------------------------------------------------------------------ #
    # Team & Access Management
    # ------------------------------------------------------------------ #
    "list_users": lambda a, k: list_users(api_key=k),
    "get_user": lambda a, k: get_user(user_id=a["user_id"], api_key=k),
    "add_user": lambda a, k: add_user(
        email=a.get("email"), name=a.get("name"), access_level=a.get("access_level"), api_key=k
    ),
    "remove_user": lambda a, k: remove_user(user_id=a["user_id"], api_key=k),
    "list_user_roles": lambda a, k: list_user_roles(api_key=k),
    "create_custom_role": lambda a, k: create_custom_role(
        name=a["name"], permissions=a["permissions"], api_key=k
    ),
    "update_user_role": lambda a, k: update_user_role(
        user_id=a["user_id"], access_level=a["access_level"], api_key=k
    ),
    # One-endpoint tools declared in more_tools.py
    **{t.name: t.handler for t in MORE_TOOLS},
}


def execute_tool(tool_name: str, arguments: dict, api_key: str):
    """Invoke the Scanova backend for a named MCP tool."""
    handler = _DISPATCH.get(tool_name)
    if handler is None:
        raise ValueError(f"Unknown tool: {tool_name}")
    return handler(arguments, api_key)

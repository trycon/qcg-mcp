"""
Human-friendly QR code design options and pattern_info builder.

All values sourced from the live Scanova docs MCP:
  https://docs.scanova.io/mcp → /api-reference/references/pattern-info.mdx
"""
import json
import re

import requests

from config import SCANOVA_BASE_URL
from api_response import REQUIRED, api_result, field_error

_BASE = SCANOVA_BASE_URL.rstrip("/")

# ---------------------------------------------------------------------------
# Design option catalogs (sourced from docs MCP pattern-info.mdx)
# ---------------------------------------------------------------------------

DATA_PATTERNS = [
    "Default", "Round", "RoundedCorners", "RotatedSquares", "connectedCircles",
    "Newone1", "Newone3", "circularDiagonal", "lightCircle", "lightSquare",
    "lightRoundedCorners", "lightCircleInSquare", "diamond", "stars", "heart",
    "cross", "signalGrid", "boltWeave", "starBurst", "metroPulse", "pulseBars",
]

GRADIENT_STYLES = ["None", "Horizontal", "Vertical", "Diagonal", "Radial"]

EYE_SHAPES = [
    "Shape0", "Shape1", "Shape2", "Shape3", "Shape4", "Shape5",
    "Shape6", "Shape7", "Shape8", "Shape9", "Shape10", "Shape15",
    "Shape30", "Shape31", "Shape32", "Shape33", "Shape35", "Shape36",
    "Shape38", "Shape39", "Shape40", "Shape41", "Shape42", "Shape43",
    "Shape44", "Shape45", "Shape46", "Shape47", "Shape48", "Shape49",
    "Shape50", "Shape51", "Shape52", "Shape53", "Shape54", "Shape55",
    "Shape57", "Shape58", "Shape59",
]

# Decorative shape containers that wrap the whole QR code
SHAPE_CONTAINER_IDS = ["1", "2", "3", "4", "5", "6", "7"]

# Frames per frame category, as the app draws them (qcg-frontend-next lib/qr/frames-data.ts FRAME_COUNTS and
# PER_FRAME): category → {frame id: (default text, its font size)}. A frame listed with text carries a text the app
# draws even when the saved design has none, and that text can be changed (frame_text); a frame left out of its
# category's map has no text. qcg-backend's frame.json allows the same ids (url 1–11, event 1–6, …).
FRAME_COUNTS = {
    "document": 10, "url": 11, "sMedia": 10, "map": 10, "image": 11, "mixedCategory": 37, "event": 6,
    "feedback": 6, "restaurant": 5, "realEstate": 6, "wedding": 8, "businessCard": 2, "dynamicVCard": 2,
}
FRAME_TEXTS = {
    "document": {1: ("View File", 9.15), 2: ("SCAN ME", 7.1), 3: ("Document", 12), 4: ("DOWNLOAD FILE", 6.7),
                 5: ("View Document", 9.15), 6: ("See Manual", 8.5), 7: ("VIEW FILE", 8.1), 8: ("VIEW NOTES", 7.8),
                 9: ("DOWNLOAD NOTES", 6.8), 10: ("SEE MENU", 11)},
    "url": {1: ("Our Website", 10.7), 2: ("Scan Me", 9.85), 3: ("Our Website", 10.9), 4: ("Visit Website", 8.75),
            8: ("SCAN ME", 8.62), 9: ("Website", 10.1), 10: ("Visit Us", 12), 11: ("NUESTRO SITIO WEB", 10.2)},
    "image": {1: ("SCAN FOR IMAGES", 10.11), 2: ("IMAGE", 11.06), 3: ("SCAN ME", 9.77), 4: ("SCAN FOR IMAGES", 7.5),
              5: ("IMAGE ALBUM", 7.24), 6: ("SCAN TO VIEW IMAGES", 5.03), 7: ("DOWNLOAD IMAGES", 8.45),
              8: ("SCAN FOR PHOTOS", 8.09), 9: ("Image", 10.45)},
    "map": {2: ("Locate Us", 10.6), 3: ("SCAN ME", 9.9), 4: ("Scan Me", 10.75), 5: ("LOCATION", 9.2),
            6: ("SCAN ME", 8), 7: ("Locate Us", 9.03), 8: ("Our Location", 8.84)},
    "sMedia": {1: ("Follow on Twitter", 8.38), 4: ("FOLLOW US", 9.26), 6: ("WhatsApp Us", 8.52),
               7: ("FOLLOW US ON FACEBOOK", 6.32), 8: ("LIKE US", 8.15), 9: ("SCAN & FOLLOW", 11.96)},
    "event": {1: ("SCAN TO JOIN", 8.1), 2: ("Join Event", 10.4), 3: ("ADD TO CALENDAR", 7),
              4: ("JOIN THE CELEBRATION", 7), 5: ("SCAN TO RSVP", 10.8)},
    "feedback": {1: ("SCAN ME", 12.1), 2: ("SHARE FEEDBACK", 9.15), 3: ("LEAVE A REVIEW", 12), 4: ("RATE US", 12.06),
                 5: ("QUICK SURVEY", 12.3)},
    "restaurant": {1: ("SCAN TO VIEW OUR MENU", 17.8), 2: ("SCAN FOR MENU", 14.2), 3: ("Scan Me To View Our Menu", 11.95),
                   4: ("SCAN TO VIEW OUR MENU", 17.8), 5: ("MENU", 38)},
    "realEstate": {4: ("SCAN HERE", 9.12), 5: ("SCAN ME", 14.15), 6: ("EXPLORE", 10.02)},
    "wedding": {2: ("SAVE THE DATE", 7.55), 3: ("YOU ARE INVITED", 6), 5: ("YOU ARE INVITED", 4.51),
                6: ("SCAN TO JOIN", 5.77), 7: ("JOIN THE CELEBRATION", 8), 8: ("SCAN TO RSVP", 9.37)},
    "businessCard": {1: ("SAVE MY CONTACT", 8), 2: ("ADD TO CONTACTS", 5.4)},
    "dynamicVCard": {1: ("SAVE MY CONTACT", 8)},
    "mixedCategory": {10: ("SCAN ME", 40.75), 11: ("SCAN ME", 47), 12: ("SCAN ME", 27.5), 15: ("SCAN ME", 31.07),
                      16: ("SCAN ME", 43.5), 28: ("Scan Me", 31.7)},
}

# Frame IDs of the default frame category, url (omit to have no frame); other categories: FRAME_COUNTS.
FRAME_IDS = list(range(1, FRAME_COUNTS["url"] + 1))

# qcg-backend patterns/components/logo.json: a logo image is an https URL ending in .png, .jpg, .jpeg or .svg (no
# query string), lower case. Anything else fails the whole save with a schema error.
LOGO_URL_PATTERN = re.compile(r"^https://[^?]+\.(png|jpg|svg|jpeg)$")

ERROR_CORRECTION_LEVELS = {
    "L": "Low — 7% recovery, highest data capacity",
    "M": "Medium — 15% recovery, default for most use cases",
    "Q": "Quartile — 25% recovery, recommended when adding a logo",
    "H": "High — 30% recovery, best for logo overlay (reduces data capacity)",
}

AVAILABLE_FONTS = [
    "Montserrat", "Inter", "Arial", "Roboto", "Noto Sans",
    "Times New Roman", "Brush Script MT", "Raleway",
    "Porsche Next", "Porsche Next Thin", "Porsche Next Bold",
    "American Typewriter", "Bungasai", "Copperplate",
]

TEXT_PLACEMENTS = [
    "center", "top", "bottom", "left", "right",
    "top-left", "top-right", "bottom-left", "bottom-right",
]

# Frame IDs that support custom text, keyed by frame category: every frame that has a text (FRAME_TEXTS). This
# used to list one frame per category (url: [10]) although url frames stop at 11 and eight of them carry text.
FRAMES_WITH_CUSTOM_TEXT = {category: sorted(texts) for category, texts in FRAME_TEXTS.items()}


def frame_catalog() -> dict:
    """Every frame category's frames for get_qr_design_options: {category: {"ids": "1–11", "default_texts":
    {id: text}, "no_text": [ids]}}."""
    out = {}
    for category, count in FRAME_COUNTS.items():
        texts = FRAME_TEXTS.get(category, {})
        out[category] = {
            "ids": f"1–{count}",
            "default_texts": {str(i): t for i, (t, _) in sorted(texts.items())},
            "no_text": [i for i in range(1, count + 1) if i not in texts],
        }
    return out


def frame_problem(frame_id, frame_category, frame_text) -> str | None:
    """Why this frame can't be saved as asked, or None: an id the category doesn't have (the backend refuses it), or
    a text on a frame that has none (the app has nowhere to draw it, so it would silently not show)."""
    if frame_id is None:
        return None
    category = frame_category or "url"
    count = FRAME_COUNTS.get(category)
    if count is None:
        return f"Unknown frame category {category!r}. Use one of: {', '.join(FRAME_COUNTS)}."
    try:
        fid = int(frame_id)
    except (TypeError, ValueError):
        return f"frame_id must be a number from 1 to {count}."
    if not 1 <= fid <= count:
        return f"The {category} frames are 1 to {count}; there is no frame {fid}."
    if frame_text and fid not in FRAME_TEXTS.get(category, {}):
        with_text = ", ".join(str(i) for i in sorted(FRAME_TEXTS.get(category, {})))
        return (f"{category} frame {fid} has no text, so \"{frame_text}\" wouldn't show. Frames with a text: "
                f"{with_text or 'none'}.")
    return None


def logo_problem(logo_url) -> str | None:
    """Why the backend would refuse this logo URL (logo.json), or None. Empty removes the logo."""
    if not logo_url:
        return None
    if not LOGO_URL_PATTERN.match(str(logo_url)):
        return ("The logo must be an https link to a .png, .jpg, .jpeg or .svg file (lower-case extension, no ?query), "
                f"e.g. https://example.com/logo.png. {logo_url!r} isn't one; upload it to the media library "
                "(upload_media) and use that link.")
    return None

DESIGN_OPTIONS = {
    "data_patterns": DATA_PATTERNS,
    "gradient_styles": GRADIENT_STYLES,
    "eye_shapes": {
        "description": "Shape codes for the three corner finder patterns (TL, TR, BL). "
                       "Shape0–Shape10 are the standard set; Shape15–Shape59 are advanced styles.",
        "values": EYE_SHAPES,
    },
    "shape_container_ids": {
        "description": "Decorative outline/container wrapped around the entire QR code (optional). "
                       "IDs 1–7.",
        "values": SHAPE_CONTAINER_IDS,
    },
    "frame_ids": {
        "description": "Decorative frame/badge around the QR code (optional), for the default frame category url: "
                       "IDs 1–11. Other frame categories have their own ids (frames). Omit for no frame.",
        "values": FRAME_IDS,
    },
    "frames": {
        "description": (
            "Every frame category's frame ids and the text each frame shows by default (default_texts; no_text: "
            "frames without a text). A frame saved without frame_text shows its default text, in the preview and "
            "the app alike. To show other words (e.g. \"Scan me\"), pass frame_text with a frame that has a text."
        ),
        "values": frame_catalog(),
    },
    "error_correction": ERROR_CORRECTION_LEVELS,
    "available_fonts": AVAILABLE_FONTS,
    "text_placements": TEXT_PLACEMENTS,
    "frames_with_custom_text": FRAMES_WITH_CUSTOM_TEXT,
    "dot_scale": "Integer 10–100. Controls module (dot) size — lower = more spacing between dots.",
    "logo_url": "HTTPS URL of a .png, .jpg, .jpeg or .svg image (no ?query) to embed in the QR center. Keep logo ≤ 30% of QR area.",
    "padding": "Integer — quiet zone margin around the QR code.",
    "background_color": "Hex #RRGGBB. Set to empty string '' for transparent background.",
    "tips": [
        "High contrast between start_color and background_color is critical for scan reliability.",
        "Use error_correction Q or H when embedding a logo.",
        "gradient_style 'None' with a single start_color = solid color (no gradient).",
        "eye_inner_color and eye_outer_color can be set independently for multi-tone eyes.",
        "frame_category should match the QR code type slug (e.g. 'url', 'document', 'map').",
        "frame_text works on every frame that has a text (frames.default_texts); without it the frame shows its "
        "default text, e.g. url frame 1 \"Our Website\", url frame 2 \"Scan Me\".",
        "shape_container wraps the entire QR; frame wraps just the QR scan area.",
    ],
}


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------

# dataInfo.logo is an object (qcg-backend qr_manager/json_schema/patterns/components/logo.json); these are the app's
# defaults for a new logo (qcg-frontend-next logo designer: excavated, size 30, margin 2).
LOGO_DEFAULTS = {"source": "logo", "excavated": True, "size": 30, "margin": 2}


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _logo_object(existing, logo_url):
    """dataInfo.logo: the existing logo (an object, or a legacy URL string) with `logo_url` as its new image."""
    if isinstance(existing, str):
        existing = {**LOGO_DEFAULTS, "url": existing} if existing else None
    if logo_url is None:
        return existing if isinstance(existing, dict) else None
    if not logo_url:
        return None  # an empty logo_url removes the logo
    base = existing if isinstance(existing, dict) else LOGO_DEFAULTS
    return {**base, "url": logo_url}


def build_pattern_info(
    pattern: str = "Default",
    start_color: str = "#000000",
    end_color: str = None,
    gradient_style: str = "None",
    dot_scale: int = None,
    background_color: str = "#ffffff",
    eye_shape: str = "Shape4",
    eye_inner_color: str = "#000000",
    eye_outer_color: str = "#000000",
    frame_id: int = None,
    frame_primary_color: str = None,
    frame_secondary_color: str = None,
    frame_text_color: str = "#FFFFFF",
    frame_bg_color: str = "#FFFFFF",
    frame_category: str = "url",
    frame_text: str = None,
    frame_text_placement: str = "center",
    frame_text_font: str = "Montserrat",
    frame_text_size: float = None,
    shape_id: str = None,
    shape_stroke_color: str = None,
    shape_bg_color: str = "#FFFFFF",
    shape_pattern_color: str = "#000000",
    shape_stroke_width: int = 5,
    shape_margin: int = 5,
    error_correction: str = "M",
    logo_url: str = None,
    padding: int = None,
    logo: dict | str = None,
) -> str:
    """
    Build a pattern_info JSON string from human-friendly parameters.
    Pass only the parameters you want to customise — all have sensible defaults.
    """
    data_info: dict = {
        "pattern": pattern,
        "gradientStyle": gradient_style,
        "startColor": start_color,
        "endColor": end_color if end_color else start_color,
    }
    if dot_scale is not None:
        data_info["dotScale"] = max(10, min(100, int(dot_scale)))
    logo_object = _logo_object(logo, logo_url)
    if logo_object is not None:
        data_info["logo"] = logo_object

    eye_entry = {
        "innerEyeColor": eye_inner_color,
        "outerEyeColor": eye_outer_color,
        "shape": eye_shape,
    }

    obj: dict = {
        "type": "qrcode",
        "version": "1.5",
        "backGroundColor": background_color,
        "dataInfo": data_info,
        "eyeInfo": {"TL": eye_entry, "TR": eye_entry, "BL": eye_entry},
        "errorCorrection": error_correction,
    }

    if frame_id is not None:
        frame: dict = {
            "id": frame_id,
            "primaryColor": frame_primary_color or start_color,
            "secondaryColor": frame_secondary_color,
            "textColor": frame_text_color,
            "bgColor": frame_bg_color,
            "category": frame_category,
        }
        # The app draws a frame's own default text when the saved design has none, while previews drew nothing:
        # the preview said "Scan me", the code said "Our Website" (A13). The text is always written out — the one
        # asked for, or the frame's default — so the preview and the saved code show the same words.
        default = FRAME_TEXTS.get(frame_category or "url", {}).get(_int(frame_id))
        text = frame_text or (default[0] if default else None)
        if text:
            frame["textConfig"] = {
                "text": text,
                "placement": frame_text_placement,
                "fontFamily": frame_text_font,
            }
            size = frame_text_size if frame_text_size is not None else (default[1] if default else None)
            if size is not None:
                frame["textConfig"]["fontSize"] = size
        obj["frame"] = frame

    if shape_id is not None:
        obj["shape"] = {
            "id": str(shape_id),
            "color": {
                "stroke": shape_stroke_color or start_color,
                "shapeBg": shape_bg_color,
                "pattern": shape_pattern_color,
            },
            "strokeWidth": shape_stroke_width,
            "margin": shape_margin,
        }

    if padding is not None:
        obj["padding"] = padding

    return json.dumps(obj)


# ---------------------------------------------------------------------------
# Apply design to an existing QR code
# ---------------------------------------------------------------------------

def extract_design_args(pi: dict) -> dict:
    """
    Reverse-map a parsed pattern_info dict back to build_pattern_info kwargs.
    Used by set_qr_design to preserve existing design settings before applying partial updates.
    """
    args: dict = {}
    di = pi.get("dataInfo", {})
    if "pattern" in di:         args["pattern"] = di["pattern"]
    if "startColor" in di:      args["start_color"] = di["startColor"]
    if "endColor" in di:        args["end_color"] = di["endColor"]
    if "gradientStyle" in di:   args["gradient_style"] = di["gradientStyle"]
    if "dotScale" in di:        args["dot_scale"] = di["dotScale"]
    if di.get("logo"):          args["logo"] = di["logo"]  # the whole object (a legacy string is converted on save)
    if "backGroundColor" in pi: args["background_color"] = pi["backGroundColor"]
    if "errorCorrection" in pi: args["error_correction"] = pi["errorCorrection"]
    if "padding" in pi:         args["padding"] = pi["padding"]
    ei = pi.get("eyeInfo", {}).get("TL", {})
    if "shape" in ei:           args["eye_shape"] = ei["shape"]
    if "innerEyeColor" in ei:   args["eye_inner_color"] = ei["innerEyeColor"]
    if "outerEyeColor" in ei:   args["eye_outer_color"] = ei["outerEyeColor"]
    frame = pi.get("frame")
    if frame:
        if "id" in frame:              args["frame_id"] = frame["id"]
        if "primaryColor" in frame:    args["frame_primary_color"] = frame["primaryColor"]
        if "secondaryColor" in frame:  args["frame_secondary_color"] = frame["secondaryColor"]
        if "textColor" in frame:       args["frame_text_color"] = frame["textColor"]
        if "bgColor" in frame:         args["frame_bg_color"] = frame["bgColor"]
        if "category" in frame:        args["frame_category"] = frame["category"]
        tc = frame.get("textConfig")
        if tc:
            if "text" in tc:        args["frame_text"] = tc["text"]
            if "placement" in tc:   args["frame_text_placement"] = tc["placement"]
            if "fontFamily" in tc:  args["frame_text_font"] = tc["fontFamily"]
            if "fontSize" in tc:    args["frame_text_size"] = tc["fontSize"]
    shape = pi.get("shape")
    if shape:
        if "id" in shape:        args["shape_id"] = shape["id"]
        sc = shape.get("color", {})
        if "stroke" in sc:       args["shape_stroke_color"] = sc["stroke"]
        if "shapeBg" in sc:      args["shape_bg_color"] = sc["shapeBg"]
        if "pattern" in sc:      args["shape_pattern_color"] = sc["pattern"]
        if "strokeWidth" in shape: args["shape_stroke_width"] = shape["strokeWidth"]
        if "margin" in shape:    args["shape_margin"] = shape["margin"]
    return args


def design_summary(pi) -> dict | None:
    """A saved design in plain terms (colours, dot pattern, eyes, frame and its text, logo, shape), from the
    pattern_info the API gives back — so a reply describes what the code really has, not what was asked for."""
    if isinstance(pi, str):
        try:
            pi = json.loads(pi)
        except (json.JSONDecodeError, TypeError):
            return None
    if not isinstance(pi, dict):
        return None
    di = pi.get("dataInfo") or {}
    eye = (pi.get("eyeInfo") or {}).get("TL") or {}
    frame = pi.get("frame") if isinstance(pi.get("frame"), dict) else None
    logo = di.get("logo")
    shape = pi.get("shape") if isinstance(pi.get("shape"), dict) else None
    return {
        "pattern": di.get("pattern"),
        "color": di.get("startColor"),
        "gradient": None if di.get("gradientStyle") in (None, "None") else
        {"style": di.get("gradientStyle"), "end_color": di.get("endColor")},
        "background_color": pi.get("backGroundColor"),
        "eye_shape": eye.get("shape"),
        "eye_colors": {"inner": eye.get("innerEyeColor"), "outer": eye.get("outerEyeColor")} if eye else None,
        "frame": {
            "id": frame.get("id"), "category": frame.get("category"),
            "text": (frame.get("textConfig") or {}).get("text"), "color": frame.get("primaryColor"),
        } if frame else None,
        "logo": (logo.get("url") if isinstance(logo, dict) else logo) or None,
        "shape": shape.get("id") if shape else None,
        "error_correction": pi.get("errorCorrection"),
    }


def design_differences(asked: dict, saved: dict | None) -> list:
    """What the saved design doesn't have of the asked one (both design_summary shapes); [] when it matches."""
    if not saved:
        return ["the saved design couldn't be read back"]
    diffs = []
    for key in ("pattern", "color", "background_color", "eye_shape", "logo", "shape"):
        if asked.get(key) is not None and str(asked.get(key)).lower() != str(saved.get(key)).lower():
            diffs.append(f"{key}: asked {asked.get(key)!r}, saved {saved.get(key)!r}")
    af, sf = asked.get("frame") or {}, saved.get("frame") or {}
    for key in ("id", "text"):
        if af.get(key) is not None and af.get(key) != sf.get(key):
            diffs.append(f"frame {key}: asked {af.get(key)!r}, saved {sf.get(key)!r}")
    return diffs


def apply_design(qrid: str, pattern_info_json: str, api_key: str) -> dict:
    """PATCH /qr/{qrid}/ — update only the pattern_info field."""
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    if not qrid:
        return field_error("qrid", REQUIRED)
    headers = {"Authorization": api_key, "Content-Type": "application/json"}
    try:
        resp = requests.patch(
            f"{_BASE}/qr/{qrid}/",
            headers=headers,
            json={"pattern_info": pattern_info_json},
        )
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}

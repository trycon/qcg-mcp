import base64
import json
import re

import requests
from config import APP_BASE_URL, SCANOVA_BASE_URL
from api_response import INVALID_ID, REQUIRED, api_result, field_error

_BASE = SCANOVA_BASE_URL.rstrip("/")


def get_url_from_user():
    """
    Prompt the user to enter a URL and name for QR code creation.
    
    This function interactively asks the user for:
    1. A URL to encode in the QR code
    2. A name for the QR code (optional, defaults to 'qrcode')
    
    The function automatically adds 'http://' prefix to URLs if not present.
    
    Returns:
        tuple: A tuple containing (url, name) where:
            - url (str): The URL to encode in the QR code
            - name (str): The name for the QR code
    
    Raises:
        ValueError: If no URL is provided by the user
    
    Example:
        >>> url, name = get_url_from_user()
        Enter the URL you want to encode in the QR code:
        URL: google.com
        Enter a name for the QR code (press Enter for default 'qrcode'):
        Name: my-google-qr
        >>> print(url, name)
        http://google.com my-google-qr
    """
    print("Enter the URL you want to encode in the QR code:")
    url = input("URL: ").strip()
    
    if not url:
        raise ValueError("URL is required to create a QR code")
    
    # Add http:// prefix if not present
    if not url.startswith(('http://', 'https://')):
        url = 'http://' + url
    
    print("Enter a name for the QR code (press Enter for default 'qrcode'):")
    name = input("Name: ").strip()
    
    # Use default name if none provided
    if not name:
        name = "qrcode"
    
    return url, name

def create_qr_code(params=None, api_key=None):
    """
    Create a new QR code with URL and name from user input or provided parameters.
    
    Args:
        params (dict, optional): Pre-defined parameters for QR code creation.
        api_key (str): Scanova API key from the MCP client
    
    Returns:
        dict: JSON response from the Scanova API containing the created QR code details.
    """
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    
    # Get URL and name from user if not provided in params
    if params is None or 'info' not in params:
        # For MCP server, we need params to be provided
        return field_error("info", REQUIRED)
    
    # Auto-serialize info (and pattern_info) if caller passed a dict instead of a JSON string
    params = _json_fields(params)
    headers = {"Authorization": f"{api_key}", "Content-Type": "application/json"}
    try:
        resp = requests.post(f"{_BASE}/qr/", headers=headers, json=params)
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}

# A downloaded file is inlined (base64) only up to this size: a big PNG or PDF as base64 filled the model's context.
MAX_INLINE_BYTES = 50 * 1024


def _download_result(resp, qrid: str, default_type: str) -> dict:
    """A download's answer: the API's download link if it gives one, else the file inline when it is small, else
    its size and where to get it (the app's QR code page)."""
    content_type = resp.headers.get("content-type", default_type)
    if "json" in content_type:
        body = api_result(resp)
        link = body.get("download_url") or body.get("url") if isinstance(body, dict) else None
        if link:
            return {"success": True, "download_url": link}
    out = {"success": True, "content_type": content_type, "size_bytes": len(resp.content)}
    if len(resp.content) <= MAX_INLINE_BYTES:
        return {**out, "data_base64": base64.b64encode(resp.content).decode("utf-8")}
    # Scanova has no download-link endpoint, so a file too big to inline comes with the link to the code's page,
    # where the app's Download button gives the same file (B: "the file is too large" left the user with nothing).
    page = f"{APP_BASE_URL}/qr/{qrid}"
    return {**out, "download_page_url": page, "note": (
        f"The file is {len(resp.content) // 1024} KB, too large to include here. Download it from the QR code's page "
        f"in the app ({page}), or ask for a smaller size or an SVG."
    )}


# Formats that carry the code's own colours. for_print=true makes Scanova send a black-and-white PDF whatever `file`
# says (qcg-backend QRCodeDownloadView: printable_qr_code), so "an SVG for print" came back as a colourless PDF (A23).
_VECTOR_OR_IMAGE = {"svg", "eps", "png", "jpg", "jpeg"}


def _download_params(params):
    """(params to send, note or None): for_print is dropped when a file format other than pdf is asked for, so the
    file comes in that format with the code's saved colours."""
    if not isinstance(params, dict):
        return params, None
    fmt = str(params.get("file") or "").lower()
    printing = params.get("for_print") in (True, "true", "True", 1, "1")
    if printing and fmt in _VECTOR_OR_IMAGE:
        kept = {k: v for k, v in params.items() if k != "for_print"}
        return kept, (f"Sent as {fmt.upper()} in the code's own colours: for_print makes a black-and-white PDF and "
                      f"would have ignored the {fmt.upper()} format.")
    if printing:
        return params, "for_print: a black-and-white PDF made for printing (the code's colours are not used)."
    return params, None


def _json_fields(params: dict) -> dict:
    """info and pattern_info are JSON strings in the API: serialize them when given as an object or list. tags is a
    comma-separated string in the API (QRCodeSerializer.tags is a CharField; a JSON list fails with "Not a valid
    string."): a list of tag names is joined (F60)."""
    out = {**params, **{k: json.dumps(params[k]) for k in ("info", "pattern_info") if isinstance(params.get(k), (dict, list))}}
    if isinstance(params.get("tags"), list):
        out["tags"] = ",".join(str(t).strip() for t in params["tags"] if str(t).strip())
    return out


def get_qr_id_from_user():
    """
    Prompt the user to enter a QR code ID for update operations.
    
    This function interactively asks the user for the ID of an existing QR code
    that they want to update or modify.
    
    Returns:
        str: The QR code ID entered by the user
    
    Raises:
        ValueError: If no QR code ID is provided by the user
    
    Example:
        >>> qr_id = get_qr_id_from_user()
        Enter the QR code ID you want to update:
        QR ID: 12345
        >>> print(qr_id)
        12345
    """
    print("Enter the QR code ID you want to update:")
    qr_id = input("QR ID: ").strip()
    
    if not qr_id:
        raise ValueError("QR ID is required to update a QR code")
    
    return qr_id

def list_qr_codes(params=None, api_key=None):
    """
    Retrieve a list of QR codes from the Scanova API.
    
    Args:
        params (dict): Query parameters for filtering and pagination.
        api_key (str): Scanova API key from the MCP client
    
    Returns:
        dict: JSON response from the Scanova API containing the list of QR codes.
    """
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}

    headers = {"Authorization": f"{api_key}", "Content-Type": "application/json"}
    try:
        resp = requests.get(f"{_BASE}/qr/", headers=headers, params=params)
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}

def update_qr_code(qrid=None, params=None, api_key=None):
    """
    Update an existing QR code with new parameters.
    
    Args:
        qrid (str): The ID of the QR code to update.
        params (dict): Parameters for QR code update.
        api_key (str): Scanova API key from the MCP client
    
    Returns:
        dict: JSON response from the Scanova API containing the updated QR code details.
    """
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    
    if not qrid:
        return field_error("qrid", REQUIRED)
    
    if not params:
        return {"error": "Nothing to update: give at least one field to change (e.g. name)."}
    params = _json_fields(params)

    headers = {"Authorization": f"{api_key}", "Content-Type": "application/json"}
    try:
        # A partial update (PATCH): only the fields being changed are sent, and the code keeps everything else. The
        # full update (PUT) needed every required field — name and qr_type were filled from the current code, but a
        # rename still failed after Confirm with "some required information was missing" (F10). qcg-backend's
        # QRCodeRetrieveUpdateDeleteView takes PATCH (partial=True) and its serializer is PATCH-friendly.
        resp = requests.patch(f"{_BASE}/qr/{qrid}/", headers=headers, json=params)
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}

def retrieve_qr_code(qrid=None, params=None, api_key=None):
    """
    Retrieve a QR code from the Scanova API.
    
    Args:
        qrid (str): The ID of the QR code to retrieve.
        params (dict, optional): Additional parameters.
        api_key (str): Scanova API key from the MCP client
    
    Returns:
        dict: JSON response from the Scanova API containing the QR code details.
    """
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    
    if not qrid:
        return field_error("qrid", REQUIRED)

    headers = {"Authorization": f"{api_key}", "Content-Type": "application/json"}
    try:
        resp = requests.get(f"{_BASE}/qr/{qrid}/", headers=headers, params=params)
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}

def download_qr_code(qrid=None, params=None, api_key=None):
    """
    Download a QR code from the Scanova API.
    
    Args:
        qrid (str): The ID of the QR code to download.
        params (dict, optional): Download parameters (size, format, etc.).
        api_key (str): Scanova API key from the MCP client
    
    Returns:
        dict: Response containing download information or error.
    """
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    
    if not qrid:
        return field_error("qrid", REQUIRED)

    params, note = _download_params(params)
    headers = {"Authorization": f"{api_key}"}
    try:
        resp = requests.get(f"{_BASE}/qr/{qrid}/download/", headers=headers, params=params)
        if resp.status_code == 200:
            out = _download_result(resp, qrid, "image/png")
            return {**out, "format_note": note} if note else out
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}

def activate_qr_code(qrid=None, params=None, api_key=None):
    """
    Activate a QR code from the Scanova API.
    
    Args:
        qrid (str): The ID of the QR code to activate.
        params (dict, optional): Additional parameters.
        api_key (str): Scanova API key from the MCP client
    
    Returns:
        dict: JSON response from the Scanova API.
    """
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    
    if not qrid:
        return field_error("qrid", REQUIRED)

    if params is None:
        params = {"is_active": True}
    
    headers = {"Authorization": f"{api_key}", "Content-Type": "application/json"}
    try:
        resp = requests.patch(f"{_BASE}/qr/{qrid}/", headers=headers, json=params)
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}

def deactivate_qr_code(qrid=None, params=None, api_key=None):
    """
    Deactivate a QR code from the Scanova API.

    Args:
        qrid (str): The ID of the QR code to deactivate.
        params (dict, optional): Additional parameters.
        api_key (str): Scanova API key from the MCP client

    Returns:
        dict: JSON response from the Scanova API.
    """
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}

    if not qrid:
        return field_error("qrid", REQUIRED)

    if params is None:
        params = {"is_active": False}

    headers = {"Authorization": f"{api_key}", "Content-Type": "application/json"}
    try:
        resp = requests.patch(f"{_BASE}/qr/{qrid}/", headers=headers, json=params)
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}


def delete_qr_code(qrid=None, api_key=None):
    """DELETE /qr/{qrid}/ — move a QR code to the Trash (restore_qr_codes brings it back); deleting one already in
    the Trash removes it permanently."""
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    if not qrid:
        return field_error("qrid", REQUIRED)
    headers = {"Authorization": f"{api_key}", "Content-Type": "application/json"}
    try:
        resp = requests.delete(f"{_BASE}/qr/{qrid}/", headers=headers)
        if resp.status_code == 204:
            return {"success": True, "message": "QR code moved to the Trash (restore_qr_codes brings it back)"}
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}


def get_qr_categories(view_type="all", api_key=None):
    """GET /qr/category/ — list available QR code categories."""
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    headers = {"Authorization": f"{api_key}", "Content-Type": "application/json"}
    try:
        resp = requests.get(
            f"{_BASE}/qr/category/",
            headers=headers,
            params={"view_type": view_type},
        )
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}


def download_qr_printable(qrid=None, size=600, name=None, api_key=None):
    """GET /qr/{qrid}/download/ with for_print=true — generate a print-optimised PDF QR code."""
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    if not qrid:
        return field_error("qrid", REQUIRED)
    headers = {"Authorization": f"{api_key}"}
    params = {"for_print": "true", "file": "pdf", "size": str(size)}
    if name:
        params["name"] = name
    try:
        resp = requests.get(f"{_BASE}/qr/{qrid}/download/", headers=headers, params=params)
        if resp.status_code == 200:
            return _download_result(resp, qrid, "application/pdf")
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}


def validate_qr_info(category=None, info=None, api_key=None):
    """
    POST /qr/validate-info/ (form-data) — validate a category + info payload
    before calling create_qr_code/update_qr_code, catching malformed `info` JSON,
    missing required fields, or invalid URLs/emails ahead of time.
    """
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    if category is None:
        return field_error("category", REQUIRED)
    if info is None:
        return field_error("info", REQUIRED)

    info_str = json.dumps(info) if isinstance(info, (dict, list)) else info
    headers = {"Authorization": f"{api_key}"}
    try:
        resp = requests.post(
            f"{_BASE}/qr/validate-info/",
            headers=headers,
            data={"category": str(category), "info": info_str},
        )
        if resp.status_code == 200:
            return {"valid": True, "message": "QR code info data is valid"}
        try:
            body = resp.json()
        except ValueError:
            body = {"detail": resp.text}
        return {"valid": False, "error": body.get("info") or body.get("detail") or body}
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}


# Static per-category `info` field reference — sourced from the Scanova docs
# (components.mdx + category-list.mdx via https://docs.scanova.io/mcp) and
# from the existing CREATE_QR_PARAMS_SCHEMA description in mcp_http/schemas.py.
# Categories not yet documented by Scanova are marked "documented": False —
# use validate_qr_info to check payloads for those instead of guessing the shape.
QR_CATEGORY_FIELDS = {
    1: {
        "name": "Website URL", "slug": "url", "documented": True,
        "info_example": {"type": "url", "data": {"url": "https://example.com"}},
        "notes": "Simple object. Required: data.url.",
    },
    # NOTE (2026-08-24): categories 2 and 3 were swapped from an earlier
    # version of this catalog — live API validation errors confirmed
    # category 2 requires type "email" and category 3 requires type "text"
    # (the reverse of what was previously documented here).
    2: {
        "name": "Email", "slug": "email", "documented": True,
        "info_example": {"type": "email", "data": {
            "to": "a@b.com", "cc": "c@b.com", "bcc": "d@b.com", "subject": "Hi", "body": "Hello",
        }},
        "notes": "Simple object. Required: data.to (NOT data.email — confirmed via real API schema). Optional: data.cc, data.bcc, data.subject, data.body.",
    },
    3: {
        "name": "Text", "slug": "text", "documented": True,
        "info_example": {"type": "text", "data": {"text": "Hello World"}},
        "notes": "Simple object. Required: data.text.",
    },
    4: {
        "name": "Phone", "slug": "phoneNumber", "documented": True,
        "info_example": {"type": "phoneNumber", "data": {"number": "7011472701"}},
        "notes": (
            "Simple object. Required: data.number (confirmed via qcg-frontend's "
            "PhoneNumberDataModel/ContactNumberModel — NOT data.phone or data.contactNumber, "
            "both of which were tried and rejected by a live validation error)."
        ),
    },
    5: {
        "name": "SMS", "slug": "sms", "documented": True,
        "info_example": {"type": "sms", "data": {"contactNumber": "7011472701", "message": "Hello"}},
        "notes": "Simple object. Required: data.contactNumber (NOT data.phone — confirmed by a live validation error). Optional: data.message.",
    },
    6: {
        "name": "WiFi", "slug": "wifi", "documented": True,
        "info_example": {"type": "wifi", "data": {"ssid": "MyNet", "password": "secret", "authentication": "WPA"}},
        "notes": "Simple object. Required: data.ssid, data.authentication (WPA|WPA2|WEP|none). Optional: data.password.",
    },
    7: {
        "name": "vCard", "slug": "vcard", "documented": True,
        "info_example": [
            {"type": "profile_info", "data": {"name": "John Doe", "title": "Engineer", "company": "Acme Inc"}},
            {"type": "contact_details", "data": {
                "emails": [{"email": "john@example.com"}],
                "phoneNumbers": [{"phoneNumber": "7011472701"}],
            }},
        ],
        "notes": (
            "Static only (not a page; Business Card is the page type). "
            "info must be a JSON ARRAY of profile/contact sections — matches qcg-backend's "
            "json_schema/categories/examples/vCard.json (there is no bare "
            "\"vcard\" type; the array elements' types come from ['profile_info', 'contact_details'], "
            "confirmed by a live validation error). profile_info.data: name, title, company (all "
            "optional, no explicit required field found). contact_details.data: emails (array of "
            "{email}), phoneNumbers (array of {phoneNumber}), website (array of {url}), addresses "
            "(array), faxes (array of {faxNumber}) — all optional arrays, include only what you have."
        ),
    },
    9: {
        "name": "Custom Page", "slug": "dynamicText", "documented": True,
        "info_example": {"type": "page_layout", "data": {"backgroundColor": "#ffffff", "sections": [
            {"type": "banner_images", "data": {"images": ["https://example.com/banner1.jpg"]}},
            {"type": "text_content", "data": {"title": "Page Title", "content": "Page content goes here"}},
        ]}},
        "notes": "Page-builder object with a sections array; section types vary (banner_images, text_content, etc.).",
    },
    10: {
        "name": "App Store", "slug": "appStore", "documented": True,
        "info_example": {"type": "appStore", "data": [
            {"type": "playStore", "url": "https://play.google.com/store/apps/details?id=com.example"},
            {"type": "appleStore", "url": "https://apps.apple.com/app/id123456789"},
        ]},
        "notes": "data is an array of {type: playStore|appleStore, url}.",
    },
    11: {
        "name": "Google Map", "slug": "map", "documented": True,
        "info_example": {"type": "map", "data": {
            "provider": "google", "latitude": 28.6139, "longitude": 77.2090,
            "placeId": "ChIJL_P_CXMEDTkRs_FGKBLBFBE", "placeName": "New Delhi, India",
        }},
        "notes": "Simple object. Required: data.provider, data.latitude, data.longitude.",
    },
    13: {
        "name": "Document", "slug": "document", "documented": True,
        "info_example": [
            {"type": "page_layout", "data": {"templateId": "default_1"}},
            {"type": "main_page", "data": {"pageTitle": "My Documents", "files": [
                {"url": "https://example.com/doc.pdf", "name": "My Document", "fileName": "doc", "size": 78482}
            ], "allowFileDownload": True}},
        ],
        "notes": "info must be a JSON ARRAY. files[].url must be a publicly accessible URL — file upload isn't supported via the API.",
    },
    14: {
        "name": "Wedding", "slug": "wedding", "documented": True,
        "info_example": [
            {"type": "page_layout", "data": {"templateName": "classic", "backgroundColor": "#ffffff"}},
            {"type": "couple_name", "data": {"first_name": "Alice", "second_name": "Bob"}},
            {"type": "description_box", "data": {"text": "Join us for our wedding"}},
        ],
        "notes": "info must be a JSON ARRAY. Shares the Event/Wedding page-builder component family.",
    },
    15: {
        "name": "Social Media", "slug": "sMedia", "documented": True,
        "info_example": [
            {"type": "page_layout", "data": {"templateName": "linear", "backgroundColor": "#ffffff"}},
            {"type": "social_media_profiles", "data": {"profiles": [
                {"platform": "instagram", "url": "https://instagram.com/handle"}
            ]}},
        ],
        "notes": "info must be a JSON ARRAY. profiles[].platform is a supported network slug (facebook, twitter, instagram, linkedin, youtube, etc.).",
    },
    16: {
        "name": "Audio", "slug": "audio", "documented": True,
        "info_example": [
            {"type": "page_layout", "data": {"templateId": "default_1"}},
            {"type": "main_page", "data": {"pageTitle": "My Playlist", "files": [
                {"url": "https://example.com/audio.mp3", "name": "Track Name", "mime": "audio/mpeg"}
            ]}},
        ],
        "notes": "info must be a JSON ARRAY. files[].url must be a publicly accessible audio URL (mp3, wav, aac, m4a) — file upload isn't supported via the API.",
    },
    17: {
        "name": "Coupon", "slug": "coupon", "documented": False,
        "notes": (
            "Blocked (2026-08-24) — this server does not support creating this category via "
            "create_qr_code. Its real info shape is unconfirmed: two sources in Scanova's own "
            "frontend codebase disagree (CouponDetailsData model vs. the live coupon-details "
            "form component), and a live API error confirmed the previously-documented flat "
            f"'coupon' shape is wrong. Tell the user to create it via {APP_BASE_URL} instead."
        ),
    },
    18: {
        "name": "Product", "slug": "product", "documented": True,
        "info_example": [
            {"type": "page_layout", "data": {"backgroundColor": "#ffffff"}},
            {"type": "description_box", "data": {"text": "Product description"}},
            {"type": "button", "data": {"text": "Buy Now", "url": "https://example.com/buy"}},
        ],
        "notes": "info must be a JSON ARRAY (page-builder style).",
    },
    19: {
        "name": "Image", "slug": "image", "documented": True,
        # qcg-backend qr_manager/json_schema/categories/image.json (and its examples/image.json): a list of design_info,
        # cover_page and main_page items. Not what the chat makes: an Image code is made with create_page ("image").
        "info_example": [
            {"type": "design_info", "data": {"color": {"button": "#585858", "text": "#FFFFFF"}, "fontFamily": "Montserrat", "fontSize": 1.25}},
            {"type": "cover_page", "data": {"coverTitle": "Our Album", "buttonText": "See Images"}},
            {"type": "main_page", "data": {"pageLayout": "list", "pageTitle": "Image Gallery", "files": [{"url": "https://example.com/image1.jpg", "name": "image1.jpg", "title": "First image"}]}},
        ],
        "notes": "info must be a JSON ARRAY of design_info, cover_page and main_page items (main_page.data.files: {url, name, title?, caption?, size?}). Made with create_page (category image) instead.",
    },
    20: {
        "name": "Event", "slug": "event", "documented": True,
        "info_example": {"type": "page_layout", "data": {"backgroundColor": "#ffffff", "eventDetails": {
            "title": "Event Title", "date": "2024-01-15", "time": "18:00", "venue": "Event Venue",
            "description": "Event description", "rsvp": {"enabled": True, "url": "https://example.com/rsvp"},
        }}},
        "notes": "Required: data.eventDetails.title, data.eventDetails.date. Shares the Wedding page-builder component family.",
    },
    23: {
        "name": "App Deep Link", "slug": "appDeepLink", "documented": True,
        "info_example": [
            {"type": "intentUri", "data": [
                {"type": "android", "uri": "https://example.com/open"},
                {"type": "ios", "uri": "https://example.com/open"},
            ]},
            {"type": "appStore", "data": [
                {"type": "playStore", "url": "https://play.google.com/store/apps/details?id=com.example"},
                {"type": "appleStore", "url": "https://apps.apple.com/app/id123456789"},
            ]},
            {"type": "fallback", "data": {"url": "https://example.com/download"}},
        ],
        "notes": (
            "info IS the ARRAY of typed sections directly — there is no outer "
            "{type:'appDeepLink'} wrapper (confirmed by a live schema check, 2026-08-24). "
            "Sections: 'intentUri' (data: array of {type: 'android'|'ios', uri}), 'appStore' "
            "(data: array of {type: 'playStore'|'appleStore', url}), 'fallback' (data: {url}). "
            "intentUri (at least one of android/ios) and fallback are both required; appStore "
            "is always optional."
        ),
    },
    24: {
        "name": "Business Card", "slug": "businessCard", "documented": False,
        "notes": (
            "Blocked (2026-08-24) — this server does not support creating this category via "
            f"create_qr_code. Tell the user to create it via {APP_BASE_URL} instead."
        ),
    },
    25: {
        "name": "Restaurant", "slug": "restaurant", "documented": False,
        "notes": (
            "Blocked (2026-08-24) — this server does not support creating this category via "
            "create_qr_code. Scanova's own docs disagree on its real info shape (a flat object "
            "in one place, a page-builder array of {page_layout, brand_info, footer_info, ...} "
            f"sections in another). Tell the user to create it via {APP_BASE_URL} instead."
        ),
    },
    44: {
        "name": "Restaurant", "slug": "restaurant", "documented": False,
        "notes": "Duplicate category ID for Restaurant — same blocked status as category 25.",
    },
    26: {"name": "Feedback", "slug": "feedback", "documented": False,
         "notes": "Not documented in the Scanova API reference yet. Use validate_qr_info to check a payload before creating."},
    27: {"name": "Real Estate", "slug": "realEstate", "documented": False,
         "notes": "Not documented in the Scanova API reference yet. Use validate_qr_info to check a payload before creating."},
    28: {"name": "Link Page", "slug": "linkPage", "documented": False,
         "notes": "Not documented in the Scanova API reference yet. Use validate_qr_info to check a payload before creating."},
    31: {"name": "GS1", "slug": "gs1", "documented": False,
         "notes": "Not documented in the Scanova API reference yet. Use validate_qr_info to check a payload before creating."},
}

# Categories whose id exists only in the account's category table (qcg-backend ships no fixture for them), keyed by
# slug: get_qr_category_fields and create_qr_code find the id in get_qr_categories at call time (qr_categories).
# Calendar (F58): qcg-backend qr_manager/json_schema/categories/calendar.json ("Static QR category") and its
# vCalendar encoder (utils._encode_static_calendar). Not the Event page (20), which is a landing page.
QR_CATEGORY_FIELDS_BY_SLUG = {
    "calendar": {
        "name": "Calendar", "slug": "calendar", "documented": True,
        "info_example": {"type": "calendar", "data": {
            "name": "Team offsite", "startDate": "2027-01-15T09:00:00", "endDate": "2027-01-15T17:00:00",
            "location": "Main hall, Pune", "description": "Planning day", "timeZone": "Asia/Kolkata",
        }},
        "notes": (
            "A calendar event people add to their phone's calendar when they scan (not the Event page, which is made "
            "with create_page). Simple object. Required: data.name, data.startDate. Optional: data.endDate, "
            "data.location, data.description, data.timeZone. Dates ISO 8601. Static only. In create_qr_code give "
            "category \"calendar\" (or its id from get_qr_categories)."
        ),
    },
}


def get_qr_category_fields(category=None, api_key=None):
    """
    Static reference (no API call for most categories) describing the `info`
    JSON shape required for a QR code category, so a caller doesn't have to
    guess it before calling create_qr_code/update_qr_code. Omit `category` to
    list all of them. `category` is an id, or a slug/name ("calendar", "SMS");
    a category known only by slug (QR_CATEGORY_FIELDS_BY_SLUG) gets its id from
    the account's category list when api_key is given.
    """
    from qr_categories import live_categories  # qr_categories imports this module

    rows = live_categories(api_key) or []

    def by_slug(slug):
        entry = QR_CATEGORY_FIELDS_BY_SLUG[slug]
        row = next((r for r in rows if r.get("slug") == slug), None)
        return {**({"id": row["id"]} if row else {}), **entry}

    if category is None:
        return {"categories": {
            **{key: _category_entry(key) for key in QR_CATEGORY_FIELDS},
            **{slug: by_slug(slug) for slug in QR_CATEGORY_FIELDS_BY_SLUG},
        }}
    try:
        key = int(category)
    except (TypeError, ValueError):
        text = str(category).strip().lower()
        slug = next((s for s, e in QR_CATEGORY_FIELDS_BY_SLUG.items() if text in (s.lower(), e["name"].lower())), None)
        if slug:
            return {"category": slug, **by_slug(slug)}
        key = next((k for k, e in QR_CATEGORY_FIELDS.items() if text in (e["slug"].lower(), e["name"].lower())), None)
        if key is None:
            return field_error("category", f"Unknown category: {category!r}. Call get_qr_categories or get_qr_category_fields with no arguments to see the categories.")
    if key not in QR_CATEGORY_FIELDS:
        row = next((r for r in rows if r["id"] == key), None)
        if row and row.get("slug") in QR_CATEGORY_FIELDS_BY_SLUG:
            return {"category": key, **by_slug(row["slug"])}
        return field_error("category", f"Unknown category ID: {key}. Call get_qr_categories or get_qr_category_fields with no arguments to see valid IDs.")
    return {"category": key, **_category_entry(key)}


# Page categories create_page makes (page_tools.PAGE_CATEGORIES): category id → create_page's category slug.
# create_qr_code turns these away (their info is a page-builder page) and points to create_page instead.
PAGE_BUILDER_CATEGORIES = {
    9: "dynamicText", 14: "wedding", 17: "coupon", 18: "product", 20: "event",
    24: "businessCard", 25: "restaurant", 26: "feedback", 27: "realEstate", 44: "restaurant",
    # The builder's document and audio pages and its social media page (Scova cross-check, 30 Dec 2026).
    13: "document", 15: "sMedia", 16: "audio",
    # Image: the builder's image (gallery) page. Its v1 info (categories/image.json: design_info, cover_page and
    # main_page items) is the legacy app's; create_page makes the v2 page the new app opens (third cross-check).
    19: "image",
}


def use_create_page(category_id: int) -> str:
    """What create_qr_code and get_qr_category_fields say for a page-builder category."""
    return (f"Use create_page with category \"{PAGE_BUILDER_CATEGORIES[category_id]}\" to make this QR code: "
            "its content is a page-builder page, which create_qr_code can't build.")


def _category_entry(key: int) -> dict:
    """QR_CATEGORY_FIELDS' entry, or for a page-builder category just its name and where to make it."""
    entry = QR_CATEGORY_FIELDS[key]
    if key in PAGE_BUILDER_CATEGORIES:
        return {"name": entry["name"], "slug": entry["slug"], "use_create_page": PAGE_BUILDER_CATEGORIES[key],
                "notes": use_create_page(key)}
    return entry


def attach_form_to_qr(qrid=None, form_id=None, api_key=None):
    """PATCH /qr/{qrid}/ — attach a lead capture form to a QR code."""
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    if not qrid:
        return field_error("qrid", REQUIRED)
    if form_id in (None, ""):
        return field_error("form_id", REQUIRED)
    headers = {"Authorization": f"{api_key}", "Content-Type": "application/json"}
    try:
        form_pk = form_id
        if not str(form_id).isdigit():
            if not re.match(r"^[A-Za-z0-9_-]{1,64}$", str(form_id)):
                return field_error("form_id", INVALID_ID)
            # The QR code's `form` field takes the form's numeric id; a
            # form_id (e.g. "F1a2b3") is looked up first.
            found = requests.get(f"{_BASE}/forms/{form_id}/", headers=headers, timeout=20)
            form = api_result(found)
            if isinstance(form, dict) and "error" in form:
                return form
            form_pk = form.get("id") if isinstance(form, dict) else None
            if not str(form_pk or "").isdigit():
                return {"error": "Couldn't find that form's id."}
        resp = requests.patch(
            f"{_BASE}/qr/{qrid}/", headers=headers, json={"form": int(form_pk)}, timeout=20
        )
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}


def detach_form_from_qr(qrid=None, api_key=None):
    """PATCH /qr/{qrid}/ — remove the lead capture form from a QR code."""
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    if not qrid:
        return field_error("qrid", REQUIRED)
    headers = {"Authorization": f"{api_key}", "Content-Type": "application/json"}
    try:
        resp = requests.patch(
            f"{_BASE}/qr/{qrid}/", headers=headers, json={"form": None}
        )
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}


def attach_lead_list_to_qr(qrid=None, lead_list_id=None, api_key=None):
    """PATCH /qr/{qrid}/ — attach a lead list to a QR code."""
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    if not qrid:
        return field_error("qrid", REQUIRED)
    if lead_list_id is None:
        return field_error("lead_list_id", REQUIRED)
    headers = {"Authorization": f"{api_key}", "Content-Type": "application/json"}
    try:
        resp = requests.patch(
            f"{_BASE}/qr/{qrid}/", headers=headers, json={"lead_list": lead_list_id}
        )
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}


def detach_lead_list_from_qr(qrid=None, api_key=None):
    """PATCH /qr/{qrid}/ — remove the lead list from a QR code."""
    if not api_key:
        return {"error": "API key is required. Please configure your Scanova API key in your MCP client."}
    if not qrid:
        return field_error("qrid", REQUIRED)
    headers = {"Authorization": f"{api_key}", "Content-Type": "application/json"}
    try:
        resp = requests.patch(
            f"{_BASE}/qr/{qrid}/", headers=headers, json={"lead_list": None}
        )
        return api_result(resp)
    except requests.RequestException as e:
        return {"error": f"API request failed: {str(e)}"}

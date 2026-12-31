"""JSON Schema fragments for MCP tool input parameters."""

from config import APP_BASE_URL

from mcp_http.more_tools import ANALYTICS_DEFAULT_DAYS, ANALYTICS_LIMITS, ANALYTICS_MAX_QR_CODES, analytics_date

# qcg-backend qr_manager/validators.py USER_SLUG_RESERVED_WORDS: endings a user can't pick.
SLUG_RESERVED_WORDS = [
    "api", "collect", "form", "preview", "wallet", "assets", "brand", "images", "pdfjs",
    "admin", "login", "logout", "signup", "register", "app", "settings", "help", "support", "account", "dashboard",
]

CREATE_QR_PARAMS_SCHEMA = {
    "type": "object",
    "description": "Scanova API create payload (POST /qr/). See https://docs.scanova.io/api-reference/endpoint/qr_manager/create",
    "properties": {
        "name": {
            "type": "string",
            "description": "Human-readable name for the QR code",
        },
        "category": {
            "description": (
                "The QR code's category: its id from get_qr_categories, or its name or slug (\"Website URL\", \"sms\", "
                "\"calendar\"), which this server turns into the id. When talking to the user, call categories by name, "
                "never by number. See the info field's description for what each category holds."
            ),
            "oneOf": [{"type": "integer"}, {"type": "string"}],
        },
        "qr_type": {
            "type": "string",
            "enum": ["dy", "st"],
            "description": (
                "dy = Dynamic (content editable after creation, scans tracked); st = Static (content fixed in the code). "
                "Each category allows Static only, Dynamic only, or both: get_qr_categories gives it per category as "
                "allowed_qr_types (st = Static only, dy = Dynamic only, bt = both). Static-only in Scanova: Text, Email, "
                "Phone, SMS, WiFi, vCard (contact card), Calendar, PayPal and Bitcoin (qcg-backend marks these schemas "
                "static; the live list is the rule). Page categories (made with create_page) are Dynamic. "
                "create_qr_code checks qr_type against the category before creating: a type the category doesn't allow "
                "is refused with the rule, and a missing one is filled in when the category allows only one."
            ),
        },
        "info": {
            "type": "string",
            "description": (
                "JSON string of QR content. The structure depends on the category.\n"
                "\n"
                "Each line: category name (slug to pass as category) and its info. Simple object format:\n"
                '  Website URL ("url"):         {"type":"url","data":{"url":"https://example.com"}}\n'
                '  Email ("email"):             {"type":"email","data":{"to":"a@b.com","cc":"c@b.com","bcc":"d@b.com","subject":"Hi","body":"Hello"}}\n'
                '                         to is required; cc, bcc, subject, body are optional.\n'
                '  Text ("text"):               {"type":"text","data":{"text":"Hello World"}}\n'
                '  Phone ("phoneNumber"):       {"type":"phoneNumber","data":{"number":"7011472701"}}\n'
                '  SMS ("sms"):                 {"type":"sms","data":{"contactNumber":"7011472701","message":"Hello"}}\n'
                '  WiFi ("wifi"):               {"type":"wifi","data":{"ssid":"MyNet","password":"secret","authentication":"WPA"}}\n'
                '                         authentication values: WPA | WPA2 | WEP | none\n'
                '  App Store ("appStore"):      {"type":"appStore","data":[{"type":"playStore","url":"https://play.google.com/store/apps/details?id=com.example"},{"type":"appleStore","url":"https://apps.apple.com/app/id123456789"}]}\n'
                '  Google Map ("map"):          {"type":"map","data":{"provider":"google","latitude":28.6139,"longitude":77.2090,"placeId":"ChIJL_P_CXMEDTkRs_FGKBLBFBE","placeName":"New Delhi, India"}}\n'
                '  Calendar ("calendar"): {"type":"calendar","data":{"name":"Team offsite","startDate":"2027-01-15T09:00:00","endDate":"2027-01-15T17:00:00","location":"Main hall","description":"Planning day","timeZone":"Asia/Kolkata"}}\n'
                "                         name and startDate required; Static only. An event people add to their calendar "
                "(give category \"calendar\"; its id varies by account) — not the Event page.\n"
                "\n"
                "IMPORTANT: note the field names above: Email uses data.to (NOT data.email), Phone uses data.number (NOT "
                "data.phone/data.contactNumber), SMS uses data.contactNumber (NOT data.phone).\n"
                "\n"
                "vCard (\"vcard\") — info is a JSON ARRAY of page-builder sections, NOT a flat "
                "\"vcard\" object:\n"
                '  [{"type":"profile_info","data":{"name":"John Doe","title":"Engineer","company":"Acme Inc"}},'
                '{"type":"contact_details","data":{"emails":[{"email":"john@example.com"}],"phoneNumbers":[{"phoneNumber":"7011472701"}]}}]\n'
                "\n"
                "App Deep Link (\"appDeepLink\") — info IS the JSON ARRAY of typed sections directly (NO "
                "outer {type,data} wrapper). intentUri (at least one of android/ios) and fallback "
                "are BOTH required; appStore is always optional:\n"
                '  [{"type":"intentUri","data":[{"type":"android","uri":"myapp://open/screen/123"},{"type":"ios","uri":"myapp://open/screen/123"}]},'
                '{"type":"appStore","data":[{"type":"playStore","url":"https://play.google.com/store/apps/details?id=com.example"},{"type":"appleStore","url":"https://apps.apple.com/app/id123456789"}]},'
                '{"type":"fallback","data":{"url":"https://example.com/download"}}]\n'
                "\n"
                "Page categories (Custom Page, Wedding, Coupon, Product, Event, Business Card, "
                "Restaurant, Feedback, Real Estate) are made "
                "with create_page, not create_qr_code: use create_page with its category slug "
                "(dynamicText, wedding, coupon, product, event, businessCard, restaurant, feedback, "
                "realEstate).\n"
                "Document, Social Media, Audio, Image, Link Page and GS1 are BLOCKED by this "
                "server — calling create_qr_code with one of these categories returns a message "
                f"telling the user to create it via {APP_BASE_URL} "
                "instead. Don't attempt to construct info for these; tell the user to use the Scanova app.\n"
                "For any other category not listed above, call get_qr_category_fields to look up "
                "the correct info schema before attempting create_qr_code."
            ),
        },
        "pattern_info": {
            "description": (
                "Raw Scanova design JSON (a string or the object). Prefer `design`, whose friendly fields this server "
                "turns into a design Scanova accepts; a hand-written pattern_info is refused by Scanova when any key "
                "is off."
            ),
            "oneOf": [{"type": "string"}, {"type": "object"}],
        },
        "custom_domain": {
            "type": "integer",
            "description": "Optional: a custom domain for the QR code's link, by its id (from list_custom_domains)",
        },
        "expire_on": {
            "type": "string",
            "description": "Optional expiration timestamp (ISO 8601, e.g. 2025-12-31T23:59:59+05:30)",
        },
        "activate_on": {
            "type": "string",
            "description": (
                "Optional scheduled start (ISO 8601, e.g. 2027-01-15T09:00:00): the QR code shows its content only from "
                "then on; before it, scanners see activate_on_text"
            ),
        },
        "activate_on_timezone": {
            "type": "string",
            "description": "Timezone of activate_on (e.g. Asia/Kolkata); the account's timezone if left out",
        },
        "activate_on_text": {
            "type": "string",
            "description": "HTML shown to scanners before activate_on",
        },
        "folder": {
            "type": "integer",
            "description": "Optional: put the new QR code in this folder, by its id (from list_folders)",
        },
        "tags": {
            "description": (
                "Optional tags, as a list of tag names ([\"menu\", \"summer\"]) or a comma-separated string; new names "
                "become new tags. Needs the tag permission on shared accounts."
            ),
            "oneOf": [{"type": "array", "items": {"type": "string"}}, {"type": "string"}],
        },
        "url_hash": {
            "type": "string",
            # The app's rule (short-url-field.tsx: 4–50) and the backend's (DynamicUrlObject.save: at least 4 on the
            # platform domain; validators.py slug_policy_error: letter or digit at both ends, USER_SLUG_RESERVED_WORDS).
            "minLength": 4,
            "maxLength": 50,
            "pattern": "^[a-zA-Z0-9](?:[a-zA-Z0-9_-]*[a-zA-Z0-9])?$",
            # Reserved, whatever the case (the backend compares lowercased).
            "not": {"enum": SLUG_RESERVED_WORDS},
            "description": (
                "Optional custom short-link ending (slug) of a Dynamic QR code, e.g. \"summer-menu\" for "
                "scnv.io/summer-menu. Scanova's rule: 4 to 50 characters, letters, digits, - and _ only, starting and "
                "ending with a letter or digit; reserved words (" + ", ".join(SLUG_RESERVED_WORDS) + ") and slugs "
                "already taken are refused."
            ),
        },
    },
    "required": ["name", "category", "qr_type", "info"],
    "additionalProperties": True,
}

UPDATE_QR_PARAMS_SCHEMA = {
    "type": "object",
    "description": (
        "Fields to update (PATCH /qr/{qrid}/, a partial update). Only include fields to change; the rest are kept. "
        "category, qr_type, and custom_domain cannot be updated after creation."
    ),
    "properties": {
        "name": {"type": "string", "description": "New display name for the QR code"},
        "info": {
            "type": ["string", "object", "array"],
            "description": (
                "Updated QR content as a JSON string, or the object itself (structure depends on original category). "
                'URL example: {"type":"url","data":{"url":"https://updated-url.com"}}. '
                "Tracking Parameters (UTM) are utm_source, utm_medium, utm_campaign… added to the URL itself "
                "(https://example.com/?utm_source=flyer), which is what the app's Link Options > Tracking Parameters "
                "(UTM) does. Conditional Redirection (Link Options > Conditional Redirection: by country, device, "
                "time…) can't be set by this tool: say so and point to the app."
            ),
        },
        "url_hash": {
            "type": "string",
            "minLength": 3,
            "maxLength": 50,
            "pattern": "^[a-zA-Z0-9_-]+$",
            "description": (
                "A new short-link ending for a Dynamic QR code (scnv.io/<url_hash>), as the app's Short URL setting "
                "changes it. WARNING: every printed or shared copy of the code with the old link stops working — "
                "tell the user before changing it, and only with their go-ahead. Taken links are refused."
            ),
        },
        "pattern_info": {
            "description": "Design updates (pattern, colors, eyes, frame)",
            "oneOf": [{"type": "string"}, {"type": "object"}],
        },
        "expire_on": {
            "type": "string",
            "description": "Expiration timestamp (ISO 8601)",
        },
        "activate_on": {
            "type": "string",
            "description": (
                "Scheduled start (ISO 8601, e.g. 2027-01-15T09:00:00): the QR code shows its content only from "
                "then on; before it, scanners see activate_on_text"
            ),
        },
        "activate_on_timezone": {
            "type": "string",
            "description": "Timezone of activate_on (e.g. Asia/Kolkata); the account's timezone if left out",
        },
        "activate_on_text": {
            "type": "string",
            "description": "HTML shown to scanners before activate_on",
        },
        "expire_on_text": {
            "type": "string",
            "description": "HTML shown when the QR code has expired",
        },
        "expire_on_timezone": {
            "type": "string",
            "description": "Timezone for expiration (e.g. Asia/Kolkata)",
        },
        "high_accuracy_confirmation": {"type": "boolean", "description": "Location QR codes: ask the scanner to confirm their location"},
        "high_accuracy_geo_fencing": {"type": "boolean", "description": "Switch geo-fencing on (true) or off (false): only scans inside a set area see the content"},
        # QCG-18611: Geo-fencing by Countries. Send with high_accuracy_geo_fencing: true.
        "high_accuracy_geo_fencing_config": {
            "type": "object",
            "description": (
                "Geo-fencing settings. Send the whole object with high_accuracy_geo_fencing: true. "
                'Country fence: {"method":"country","countries":["US","IN"],"fallback":"message",'
                '"displayText":"Not available in your country"}. Radius fence: {"method":"radius",'
                '"mapLocation":{"latitude":40.71,"longitude":-74.0},"range":500,"unit":"ft","fallback":"redirect",'
                '"redirectUrl":"https://example.com"}. With no method it is a radius fence. A country fence '
                "uses the scanner's GPS location, or their IP address if they don't share it."
            ),
            "properties": {
                "method": {
                    "type": "string",
                    "enum": ["radius", "country"],
                    "description": "radius: an area around a point. country: a list of countries",
                },
                "countries": {
                    "type": "array",
                    "items": {"type": "string", "pattern": "^[A-Za-z]{2}$"},
                    "description": "Countries allowed to see the content, as ISO 3166-1 alpha-2 codes (method country; at least one)",
                },
                "mapLocation": {
                    "type": "object",
                    "description": "Centre of a radius fence",
                    "properties": {
                        "latitude": {"type": "number", "description": "Latitude of the centre"},
                        "longitude": {"type": "number", "description": "Longitude of the centre"},
                        "placeName": {"type": "string", "description": "Label for the place"},
                    },
                },
                "range": {"type": "number", "description": "Radius of a radius fence, in unit"},
                "unit": {"type": "string", "enum": ["ft", "m", "km", "mi"], "description": "Unit of range"},
                "fallback": {
                    "type": "string",
                    "enum": ["message", "redirect"],
                    "description": "What people outside the fence get: a message (displayText) or a redirect (redirectUrl)",
                },
                "displayText": {"type": "string", "description": "Message (plain text or HTML) for fallback message"},
                "redirectUrl": {"type": "string", "description": "URL for fallback redirect"},
            },
        },
        "high_accuracy_mode": {"type": "boolean", "description": "Ask people who scan for their exact location (true) or not (false)"},
        "high_accuracy_mode_text": {"type": "string", "description": "The message shown when asking for their location"},
        "lead_list": {
            "description": "Lead list ID to capture leads; use null to remove association",
            "oneOf": [{"type": "integer"}, {"type": "null"}],
        },
        "minimum_age": {"type": "integer", "description": "Minimum age to access content"},
        "password": {"type": "string", "description": "Password to protect QR code content"},
        "is_active": {
            "type": "boolean",
            "description": "Activate (true) or deactivate (false) the QR code",
        },
    },
    "minProperties": 1,
    "additionalProperties": True,
}

DOWNLOAD_QR_PARAMS_SCHEMA = {
    "type": "object",
    "description": "Download options (GET /qr/{qrid}/download/ query parameters)",
    "properties": {
        "file": {
            "type": "string",
            "enum": ["png", "jpg", "svg", "pdf", "eps"],
            "default": "png",
            "description": "Output format: png or jpg (images), svg (vector, best for print and packaging), pdf, eps (vector, for designers)",
        },
        "size": {
            "type": "integer",
            "minimum": 10,
            "maximum": 1000,
            "default": 300,
            "description": "Image width and height in pixels",
        },
        "for_print": {
            "type": "boolean",
            "default": False,
            "description": (
                "true: a plain black-and-white PDF made for printing, which ignores the code's colours, design and "
                "the file format. Leave it false for a print file in the code's own colours (file svg, pdf or eps); "
                "with file svg or eps it is ignored."
            ),
        },
    },
    "additionalProperties": False,
}

QRID_SCHEMA = {
    "type": "string",
    "description": "Which QR code: its qrid, e.g. Qc22580d20dd14c44 (from list_qr_codes)",
}

# ---------------------------------------------------------------------------
# QR Code Creation & Validation
# ---------------------------------------------------------------------------

GET_QR_CATEGORY_FIELDS_SCHEMA = {
    "type": "object",
    "properties": {
        "category": {
            "description": "The category to look up: its id, name or slug (e.g. \"Website URL\", \"sms\", \"calendar\"). Omit to list all categories.",
            "oneOf": [{"type": "integer"}, {"type": "string"}],
        },
    },
}

OPEN_QR_CODE_CREATION_FORM_SCHEMA = {
    "type": "object",
    "description": (
        "Show an interactive QR code creation form. Use this when the user wants "
        "to create a QR code but hasn't provided enough information yet (missing "
        "or ambiguous name/category/content) — do not guess or invent placeholder "
        "values in that case."
    ),
    "properties": {
        "name": {"type": "string", "description": "Pre-fill the QR name, if already known"},
        "category": {
            "description": "Pre-fill the category ID, if already known",
            "oneOf": [{"type": "integer"}, {"type": "string"}],
        },
        "qr_type": {
            "type": "string",
            "enum": ["dy", "st"],
            "description": "Pre-fill dynamic/static, if already known",
        },
    },
}

VALIDATE_QR_INFO_SCHEMA = {
    "type": "object",
    "description": "Validate a category + info payload before create_qr_code/update_qr_code.",
    "properties": {
        "category": {
            "description": "QR code category ID (see get_qr_categories / get_qr_category_fields).",
            "oneOf": [{"type": "integer"}, {"type": "string"}],
        },
        "info": {
            "type": "string",
            "description": "JSON string of QR content, matching the shape for the given category (see get_qr_category_fields).",
        },
        "qr_type": {
            "type": "string",
            "enum": ["dy", "st"],
            "description": "The mode you mean to create it in (dy Dynamic, st Static): checked against what the type allows.",
        },
    },
    "required": ["category", "info"],
}

# ---------------------------------------------------------------------------
# Analytics
# ---------------------------------------------------------------------------

_FILTER_BY_SCHEMA = {
    "type": "string",
    "enum": ["qrid", "tags", "folder"],
    "description": "Filter by: 'qrid' = specific IDs, 'tags' = tag names, 'folder' = folder ID",
}
_Q_SCHEMA = {
    "type": "array",
    "items": {"type": "string"},
    "description": "List of QR code IDs, tags, or folder IDs depending on filter_by",
}

ACCOUNT_STATS_SCHEMA = {
    "type": "object",
    "properties": {
        "fields": {
            "type": "array",
            "items": {
                "type": "string",
                "enum": [
                    "total_qr_count", "static_qr_count", "dynamic_qr_count",
                    "total_scan_count", "total_designer_qr_count",
                    "custom_domain_count", "lead_list_count", "shared_user_count",
                ],
            },
            "description": "Which totals to include (omit for all)",
        }
    },
}

# Left out, from_date and to_date default to the last 30 days (to_date today); they used to be required, and a call
# without them failed. Given dates go to the API unchanged.
_DEFAULTED = f" Default: the last {ANALYTICS_DEFAULT_DAYS} days, today included."

GET_QR_ANALYTICS_SCHEMA = {
    "type": "object",
    "description": ANALYTICS_LIMITS,
    "properties": {
        "filter_by": _FILTER_BY_SCHEMA,
        "q": {
            **_Q_SCHEMA,
            "maxItems": ANALYTICS_MAX_QR_CODES,
            "description": f"{_Q_SCHEMA['description']}; at most {ANALYTICS_MAX_QR_CODES} QR codes in all",
        },
        "types": {
            "type": "array",
            "items": {
                "type": "string",
                "enum": [
                    "count", "qr", "device", "os", "browser", "date",
                    "handset", "geography", "geo_location", "age", "day_time",
                ],
            },
            "description": "Metric breakdowns to retrieve",
        },
        "from_date": analytics_date("Start date; not after to_date." + _DEFAULTED),
        "to_date": analytics_date("End date." + _DEFAULTED),
        "exclude_bot_scan": {"type": "boolean", "default": False, "description": "Leave out scans from bots"},
    },
    "required": ["filter_by", "q", "types"],
}

GET_ACCOUNT_SCAN_BREAKDOWN_SCHEMA = {
    "type": "object",
    "description": ANALYTICS_LIMITS,
    "properties": {
        k: v for k, v in GET_QR_ANALYTICS_SCHEMA["properties"].items() if k not in ("filter_by", "q")
    },
    "required": ["types"],
}

EXPORT_ANALYTICS_SCHEMA = {
    "type": "object",
    "description": ANALYTICS_LIMITS,
    "properties": {
        "filter_by": _FILTER_BY_SCHEMA,
        "q": _Q_SCHEMA,
        "from_date": analytics_date("Start date; not after to_date"),
        "to_date": analytics_date("End date"),
        "file_format": {
            "type": "string",
            "enum": ["xls", "xlsx", "pdf"],
            "default": "xlsx",
            "description": "Output file format",
        },
        "exclude_bot_scan": {"type": "boolean", "default": False},
    },
    "required": ["filter_by", "q", "from_date", "to_date"],
}

EXPORT_RAW_SCANS_SCHEMA = {
    "type": "object",
    "description": ANALYTICS_LIMITS,
    "properties": {
        "filter_by": _FILTER_BY_SCHEMA,
        "q": _Q_SCHEMA,
        "from_date": analytics_date("Start date; not after to_date"),
        "to_date": analytics_date("End date"),
        "file_format": {
            "type": "string",
            "enum": ["csv", "xls", "xlsx"],
            "default": "csv",
        },
        "scan_type": {
            "type": "string",
            "enum": ["raw", "raw_bot"],
            "default": "raw",
            "description": "'raw' for real scans, 'raw_bot' to include bot scans",
        },
        "exclude_bot_scan": {"type": "boolean", "default": False},
    },
    "required": ["filter_by", "q", "from_date", "to_date"],
}

# ---------------------------------------------------------------------------
# Folders
# ---------------------------------------------------------------------------

FOLDER_TYPE_SCHEMA = {
    "type": "string",
    "enum": ["qr", "page"],
    "description": "'qr' for QR code folders, 'page' for page folders",
}
FOLDER_ID_SCHEMA = {"type": "integer", "description": "Which folder: its numeric id (from list_folders)"}

CREATE_FOLDER_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "Folder name"},
        "folder_type": FOLDER_TYPE_SCHEMA,
        "qr_code_ids": {
            "type": "array",
            "items": {"type": "string"},
            "maxItems": 100,
            "description": (
                "Optional: QR codes (qrids) to move into the new folder in the same step. The answer lists the ones "
                "moved and any that failed, with the reason."
            ),
        },
    },
    "required": ["name", "folder_type"],
}

LIST_FOLDERS_SCHEMA = {
    "type": "object",
    "properties": {"folder_type": FOLDER_TYPE_SCHEMA},
    "required": ["folder_type"],
}

UPDATE_FOLDER_SCHEMA = {
    "type": "object",
    "properties": {
        "folder_id": FOLDER_ID_SCHEMA,
        "name": {"type": "string", "description": "New folder name"},
    },
    "required": ["folder_id", "name"],
}

DELETE_FOLDER_SCHEMA = {
    "type": "object",
    "properties": {
        "folder_id": FOLDER_ID_SCHEMA,
        "move_to_uncategorized": {
            "type": "boolean",
            "default": True,
            "description": "Move contained QR codes to uncategorized instead of deleting",
        },
        "delete_permanently": {
            "type": "boolean",
            "default": False,
            "description": "Permanently delete contained QR codes",
        },
    },
    "required": ["folder_id"],
}

MOVE_QR_TO_FOLDER_SCHEMA = {
    "type": "object",
    "properties": {
        "folder_id": {**FOLDER_ID_SCHEMA, "description": "The folder to move them into: its numeric id (from list_folders)"},
        "qr_code_ids": {
            "type": "array",
            "items": {"type": "string"},
            "description": "QR code IDs to move",
        },
        "from_folder_id": {
            "type": "integer",
            "description": "Source folder ID (omit for uncategorized)",
        },
    },
    "required": ["folder_id", "qr_code_ids"],
}

UNASSIGN_QR_FROM_FOLDER_SCHEMA = {
    "type": "object",
    "properties": {
        "folder_id": FOLDER_ID_SCHEMA,
        "qr_code_ids": {
            "type": "array",
            "items": {"type": "string"},
            "description": "QR code IDs to remove from the folder",
        },
    },
    "required": ["folder_id", "qr_code_ids"],
}

# ---------------------------------------------------------------------------
# Forms
# ---------------------------------------------------------------------------

FORM_ID_SCHEMA = {"type": "string", "description": "Which form: its form_id, e.g. F1a2b3c (from list_forms)"}

LIST_FORMS_SCHEMA = {
    "type": "object",
    "properties": {
        "is_active": {"type": "boolean", "description": "Filter by active status (omit for all)"},
    },
}

CREATE_FORM_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "Form name (for the account's list of forms)"},
        "title": {"type": "string", "description": "The title people see at the top of the form"},
        "description": {"type": "string", "description": "Text under the title"},
        "questions": {
            "type": "array",
            "minItems": 1,
            "maxItems": 40,
            "description": "The questions, in order",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "maxLength": 200, "description": "The question as people will read it"},
                    "type": {
                        "type": "string",
                        "enum": [
                            "shortAnswer", "paragraph", "email", "phoneNumber", "number",
                            "multipleChoice", "checkbox", "dropdown", "linearScale",
                            "dateFormat", "timeFormat", "starRating", "emoji", "likeDislike",
                        ],
                        "default": "shortAnswer",
                        "description": "The answer type; multipleChoice, checkbox and dropdown need options",
                    },
                    "options": {"type": "array", "items": {"type": "string", "maxLength": 200}, "description": "Choices, for multipleChoice/checkbox/dropdown"},
                    "required": {"type": "boolean", "default": False, "description": "Must be answered before the form can be sent (default false)"},
                    "description": {"type": "string", "description": "Help text under the question"},
                },
                "required": ["question"],
            },
        },
        "submit_label": {"type": "string", "maxLength": 100, "description": "The submit button's text (default Submit)"},
        "thank_you": {"type": "string", "description": "Message shown after someone submits"},
        "data": {
            "type": "array",
            "items": {"type": "object"},
            "description": (
                "Advanced, instead of title/questions: the form's blocks as Scanova stores them, "
                "e.g. [{\"type\": \"form_details\", \"data\": {\"title\": ..., \"questions\": [...]}}, "
                "{\"type\": \"submit_button\", \"data\": {\"label\": \"Send\"}}]"
            ),
        },
        "qr_id": {"type": "string", "description": "A dynamic QR code's qrid to attach immediately on creation"},
        "theme_id": {"type": "integer", "description": "An active theme's ID to style the form's public page"},
        "theme_overrides": {"type": "object", "description": "Partial theme token overrides layered on theme_id"},
    },
    "required": ["name"],
}

UPDATE_FORM_SCHEMA = {
    "type": "object",
    "properties": {
        "form_id": FORM_ID_SCHEMA,
        "name": {"type": "string", "description": "New form name"},
        "is_active": {"type": "boolean", "description": "Enable or disable the form"},
    },
    "required": ["form_id"],
}

# ---------------------------------------------------------------------------
# Lead Lists
# ---------------------------------------------------------------------------

LEAD_LIST_ID_SCHEMA = {
    "type": "string",
    "description": (
        "Lead list string identifier — use the lead_id field (e.g. 'L3f4cc7db5bda42ee') "
        "returned by list_lead_lists. Do NOT use the numeric id field; the API only accepts the lead_id string."
    ),
}

LIST_LEAD_LISTS_SCHEMA = {
    "type": "object",
    "properties": {
        "is_active": {"type": "boolean", "description": "Filter by active status (omit for all)"},
    },
}

UPDATE_LEAD_LIST_SCHEMA = {
    "type": "object",
    "properties": {
        "lead_list_id": LEAD_LIST_ID_SCHEMA,
        "name": {"type": "string", "description": "New lead list name"},
        "is_active": {"type": "boolean", "description": "Enable or disable the lead list"},
    },
    "required": ["lead_list_id"],
}

# ---------------------------------------------------------------------------
# Tags
# ---------------------------------------------------------------------------

LIST_TAGS_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "Only tags whose name starts with this (not case-sensitive)"},
        "page": {"type": "integer", "description": "Page number (default 1)"},
        "page_size": {"type": "integer", "minimum": 1, "maximum": 100, "default": 10, "description": "Tags per page (default 10)"},
    },
}

# ---------------------------------------------------------------------------
# Account & Billing
# ---------------------------------------------------------------------------

GET_CURRENT_PLAN_SCHEMA = {"type": "object", "properties": {}}

# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------

USER_ID_SCHEMA = {"type": "string", "description": "Which team member: their user id (from list_users)"}

ADD_USER_SCHEMA = {
    "type": "object",
    "properties": {
        "email": {"type": "string", "format": "email", "description": "Email address to invite"},
        "name": {"type": "string", "minLength": 1, "maxLength": 20, "description": "The new user's name (at most 20 characters)"},
        "access_level": {
            "type": "integer",
            "description": "Which role to give them: the role's id (from list_user_roles)",
        },
    },
    # qcg-backend's MultiUserSerializer requires email, name and access_level (the role's pk); the old
    # {email, role} body failed every time.
    "required": ["email", "name", "access_level"],
}

CREATE_CUSTOM_ROLE_SCHEMA = {
    "type": "object",
    "description": "Create a custom role (requires a dedicated plan quota — a 403 means the plan doesn't include it).",
    "properties": {
        "name": {"type": "string", "description": "Role name; must be unique among this account's roles"},
        "permissions": {
            "type": "array",
            "items": {"type": "integer"},
            "description": "Permission IDs to grant, from list_user_roles' permissions[].id values",
        },
    },
    "required": ["name", "permissions"],
}

UPDATE_USER_ROLE_SCHEMA = {
    "type": "object",
    "properties": {
        "user_id": USER_ID_SCHEMA,
        "access_level": {"type": "integer", "description": "The new role: the role's id (from list_user_roles), as add_user takes it"},
    },
    "required": ["user_id", "access_level"],
}

# ---------------------------------------------------------------------------
# Docs MCP bridge
# ---------------------------------------------------------------------------

QUERY_DOCS_SCHEMA = {
    "type": "object",
    "properties": {
        "mode": {
            "type": "string",
            "enum": ["search", "filesystem"],
            "description": (
                "'search' — semantic full-text search across all Scanova API docs. "
                "'filesystem' — run a read-only shell command (rg, cat, head, tree, ls, jq…) "
                "on the docs virtual filesystem rooted at /."
            ),
        },
        "query": {
            "type": "string",
            "description": "Search query (for mode='search') or shell command (for mode='filesystem'). "
                           "Filesystem examples: 'cat /api-reference/references/pattern-info.mdx', "
                           "'tree / -L 2', 'rg -il \"pattern\" /'",
        },
    },
    "required": ["mode", "query"],
}

# ---------------------------------------------------------------------------
# QR Code Design
# ---------------------------------------------------------------------------

SET_QR_DESIGN_SCHEMA = {
    "type": "object",
    "description": (
        "Apply a visual design to an existing QR code. "
        "All design fields are optional — omit any you don't want to change. "
        "Call get_qr_design_options first to see all available patterns, eye shapes, and frame IDs."
    ),
    "properties": {
        "qrid": {"type": "string", "description": "Which QR code to restyle: its qrid (from list_qr_codes)"},
        "pattern": {
            "type": "string",
            "description": (
                "Data module pattern shape. Options: Default, Round, RoundedCorners, "
                "RotatedSquares, connectedCircles, Newone1, Newone3, circularDiagonal, "
                "lightCircle, lightSquare, lightRoundedCorners, lightCircleInSquare, "
                "diamond, stars, heart, cross, signalGrid, boltWeave, starBurst, "
                "metroPulse, pulseBars"
            ),
            "default": "Default",
        },
        "start_color": {
            "type": "string",
            "description": "Primary/start color of data modules. Hex #RRGGBB. Default: #000000",
        },
        "end_color": {
            "type": "string",
            "description": "End color for gradient. Omit or same as start_color for solid color.",
        },
        "gradient_style": {
            "type": "string",
            "enum": ["None", "Horizontal", "Vertical", "Diagonal", "Radial"],
            "description": "Gradient direction. Use 'None' for solid color.",
            "default": "None",
        },
        "dot_scale": {
            "type": "integer",
            "minimum": 10,
            "maximum": 100,
            "description": "Module (dot) size scale 10–100. Lower = more spacing between dots.",
        },
        "background_color": {
            "type": "string",
            "description": "QR canvas background color. Hex #RRGGBB, or empty string '' for transparent.",
            "default": "#ffffff",
        },
        "eye_shape": {
            "type": "string",
            "description": (
                "Corner finder pattern shape. Standard: Shape0–Shape10. "
                "Advanced: Shape15, Shape30–Shape59 (various). "
                "Default: Shape4"
            ),
            "default": "Shape4",
        },
        "eye_inner_color": {
            "type": "string",
            "description": "Color of the inner square of the corner eyes. Hex #RRGGBB.",
            "default": "#000000",
        },
        "eye_outer_color": {
            "type": "string",
            "description": "Color of the outer border of the corner eyes. Hex #RRGGBB.",
            "default": "#000000",
        },
        "error_correction": {
            "type": "string",
            "enum": ["L", "M", "Q", "H"],
            "description": "L=7%, M=15% (default), Q=25% (use with logo), H=30% (best for logo overlay)",
            "default": "M",
        },
        "logo_url": {
            "type": "string",
            "description": (
                "HTTPS link to a .png, .jpg, .jpeg or .svg image (no ?query) to put in the centre; Scanova refuses "
                "any other link. Empty string removes the logo. Keep ≤ 30% of QR area."
            ),
        },
        "frame_id": {
            "type": "integer",
            "minimum": 1,
            # mixedCategory has the most frames (37); each category's own range is in get_qr_design_options' frames.
            "maximum": 37,
            "description": (
                "Decorative frame: its id within frame_category (url frames are 1–11; other categories' ids are in "
                "get_qr_design_options' frames). Omit for no frame. A frame without frame_text shows its default "
                "text (e.g. url 1 \"Our Website\", url 2 \"Scan Me\")."
            ),
        },
        "frame_primary_color": {
            "type": "string",
            "description": "Main frame color. Defaults to start_color if omitted.",
        },
        "frame_secondary_color": {
            "type": "string",
            "description": "Secondary frame color for two-tone frames. Null for single-color frames.",
        },
        "frame_text_color": {
            "type": "string",
            "description": "Color of any text inside the frame.",
            "default": "#FFFFFF",
        },
        "frame_bg_color": {
            "type": "string",
            "description": "Background color of the frame area (behind the QR scan region).",
            "default": "#FFFFFF",
        },
        "frame_category": {
            "type": "string",
            "enum": ["url", "document", "image", "map", "sMedia", "event", "feedback", "restaurant", "realEstate",
                     "wedding", "businessCard", "dynamicVCard", "mixedCategory"],
            "description": "Which set of frames frame_id is from (default url, the Website frames).",
            "default": "url",
        },
        "frame_text": {
            "type": "string",
            "maxLength": 40,
            "description": (
                "The words shown on the frame, e.g. \"Scan me\". Works on every frame that has a text (see "
                "get_qr_design_options' frames.default_texts); a frame without text refuses it. Leave it out and the "
                "frame shows its own default text, which is then saved too."
            ),
        },
        "frame_text_placement": {
            "type": "string",
            "enum": ["center", "top", "bottom", "left", "right", "top-left", "top-right", "bottom-left", "bottom-right"],
            "description": "Placement of the custom frame text.",
            "default": "center",
        },
        "frame_text_font": {
            "type": "string",
            "description": "Font for frame text. Options: Montserrat, Inter, Arial, Roboto, Noto Sans, Times New Roman, Brush Script MT, Raleway, and more.",
            "default": "Montserrat",
        },
        "shape_id": {
            "type": "string",
            "enum": ["1", "2", "3", "4", "5", "6", "7"],
            "description": "Decorative shape container wrapped around the entire QR code. Omit for no shape.",
        },
        "shape_stroke_color": {
            "type": "string",
            "description": "Border/stroke color of the shape container.",
        },
        "shape_bg_color": {
            "type": "string",
            "description": "Fill color inside the shape container.",
            "default": "#FFFFFF",
        },
        "shape_pattern_color": {
            "type": "string",
            "description": "Color of decorative dots/pattern inside the shape.",
            "default": "#000000",
        },
        "shape_stroke_width": {
            "type": "integer",
            "minimum": 0,
            "maximum": 10,
            "description": "Stroke width of the shape border (0–10).",
            "default": 5,
        },
        "shape_margin": {
            "type": "integer",
            "minimum": 0,
            "maximum": 10,
            "description": "Margin between shape border and QR code (0–10).",
            "default": 5,
        },
        "padding": {
            "type": "integer",
            "description": "Quiet zone (empty margin) around the QR code.",
        },
        "accept_risk": {
            "type": "boolean",
            "description": (
                "The design is checked before saving (colour contrast, logo and error correction, and a real "
                "scan test). One that fails isn't saved unless this is true — only set it when the user has seen "
                "the warning and still wants it."
            ),
        },
    },
    "required": ["qrid"],
}

# Same design fields, for a preview that's never saved.
PREVIEW_QR_DESIGN_SCHEMA = {
    "type": "object",
    "description": (
        "Preview a QR design without saving it: returns the design (pattern_info), scan-safety checks, a real "
        "scan test and a rendered image. With qrid, the changes apply over that code's current design; for a new "
        "code pass content (what it will encode, e.g. its URL). Show the preview and checks before set_qr_design."
    ),
    "properties": {
        **{k: v for k, v in SET_QR_DESIGN_SCHEMA["properties"].items() if k not in ("qrid", "accept_risk")},
        "qrid": {"type": "string", "description": "An existing QR code to preview a new design for (optional)."},
        "content": {"type": "string", "description": "What a new QR code will encode, e.g. https://example.com (when there's no qrid)."},
        "render": {"type": "boolean", "description": "Include a rendered image (default true). Apps that draw QR designs themselves can pass false.", "default": True},
        "format": {"type": "string", "enum": ["png", "svg"], "description": "Image format of the preview (default png).", "default": "png"},
    },
}

# create_qr_code takes the same design fields as set_qr_design, built into pattern_info by this server (A9: a
# hand-written pattern_info failed the backend's design schema and the code was saved without its design, or not at
# all).
DESIGN_FIELDS_SCHEMA = {
    "type": "object",
    "description": (
        "The new code's design, with the same fields as set_qr_design (colours, dot pattern, eyes, frame and "
        "frame_text, logo_url…): this server builds and checks it, and the answer reports the design that was saved. "
        "Use this instead of pattern_info."
    ),
    "properties": {k: v for k, v in SET_QR_DESIGN_SCHEMA["properties"].items() if k not in ("qrid", "accept_risk")},
}
CREATE_QR_PARAMS_SCHEMA["properties"]["design"] = DESIGN_FIELDS_SCHEMA
CREATE_QR_PARAMS_SCHEMA["properties"]["accept_risk"] = {
    "type": "boolean",
    "description": "Save a design that fails the scan-safety checks anyway (only after the user has seen the warning).",
}

LIST_CUSTOM_DOMAINS_SCHEMA = {"type": "object", "properties": {}}

# ---------------------------------------------------------------------------
# Additional QR Code Operations
# ---------------------------------------------------------------------------

GET_QR_CATEGORIES_SCHEMA = {
    "type": "object",
    "properties": {
        "view_type": {
            "type": "string",
            "enum": ["all", "recommended", "use_case", "content_type", "favourite"],
            "default": "all",
            "description": "Which categories to show: all (default), recommended, by use case, by content type, or favourites",
        }
    },
}

DOWNLOAD_QR_PRINTABLE_SCHEMA = {
    "type": "object",
    "properties": {
        "qrid": {"type": "string", "description": "Scanova QR code ID"},
        "size": {
            "type": "integer",
            "minimum": 300,
            "maximum": 600,
            "default": 600,
            "description": "Output size in pixels",
        },
        "name": {"type": "string", "description": "Filename for the downloaded PDF (optional)"},
    },
    "required": ["qrid"],
}

ATTACH_FORM_TO_QR_SCHEMA = {
    "type": "object",
    "properties": {
        "qrid": {"type": "string", "description": "Which QR code: its qrid, e.g. Qc22580d20dd14c44 (from list_qr_codes)"},
        "form_id": {"type": ["integer", "string"], "description": "The form to attach: its numeric id, or its form_id (e.g. F1a2b3c)"},
    },
    "required": ["qrid", "form_id"],
}

ATTACH_LEAD_LIST_TO_QR_SCHEMA = {
    "type": "object",
    "properties": {
        "qrid": {"type": "string", "description": "Which QR code: its qrid, e.g. Qc22580d20dd14c44 (from list_qr_codes)"},
        "lead_list_id": {"type": "integer", "description": "The lead list to attach: its numeric id (from list_lead_lists)"},
    },
    "required": ["qrid", "lead_list_id"],
}

# ---------------------------------------------------------------------------
# Original QR schemas (below)
# ---------------------------------------------------------------------------

LIST_QR_CODES_INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "page": {
            "type": "integer",
            "minimum": 1,
            "default": 1,
            "description": "Page number for pagination",
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 20,
            "default": 10,
            "description": (
                "Number of results per page, capped at 20. To fetch more "
                "than 20 QR codes, make additional calls incrementing "
                "'page' rather than raising this value."
            ),
        },
        "search": {
            "type": "string",
            "description": "Only QR codes whose name matches this search",
        },
        "is_page": {
            "type": "boolean",
            "description": (
                "Filter by content type: true = Pages only, false = QR Codes only. "
                "Omit to list everything (QR codes and Pages combined)."
            ),
        },
        "qr_type": {
            "type": "string",
            "enum": ["dy", "st"],
            "description": "Only Dynamic (dy) or only Static (st) QR codes. Use it to answer \"which of my codes are static\".",
        },
        "status": {
            "type": "string",
            "description": (
                "Only codes in this state: active, inactive or draft (never-published page-builder codes), or several "
                "comma-separated (\"active,inactive\")"
            ),
        },
        "category": {
            "type": "string",
            "description": "Only codes of these categories, by slug (from get_qr_categories), comma-separated, e.g. \"vcard,sms\"",
        },
        "folder": {
            "type": "integer",
            "description": "Only codes in this folder, by its id (from list_folders)",
        },
    },
}

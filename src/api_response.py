"""Turn a Scanova API HTTP response into what the tools return.

Every API module used to `return resp.json()`, dropping the HTTP status: a 404,
403 or 401 from the Scanova API reached the model as a *successful* result.
`api_result` keeps the body on success and marks a failure as one — `{"error":
<body>, "status_code": <n>}`, which the normalizer reports as `ok: false`
(and the server as a tool error, `isError: true`) with the real status code.
"""

import requests


REQUIRED = "This field is required."
INVALID_ID = "Not a valid id."


def field_error(field: str, message: str, status_code: int = 400) -> dict:
    """An input error this server finds itself, in the shape the Scanova API (DRF) uses for its own:
    `{"<field>": ["message"]}`, so a client can show the message under that field."""
    return {"error": {field: [message]}, "status_code": status_code}


def missing_fields(a: dict, *keys: str) -> dict | None:
    """A field error for every one of `keys` that `a` leaves out or empty; None when all are there."""
    gone = [k for k in keys if a.get(k) in (None, "", [])]
    return {"error": {k: [REQUIRED] for k in gone}, "status_code": 400} if gone else None


def lookup_error(result, message: str):
    """The error for a lookup that failed. Only a 404 is "not found" (`message`); any other failure — a rejected
    sign-in (401), no permission (403), Scanova down — is the API's own error with its status code, so an expired
    credential still reads as one and the client can sign in again. (str: a message; dict: the upstream error.)"""
    if isinstance(result, dict) and "error" in result and result.get("status_code") != 404:
        return result
    return message


def not_found(result, message: str) -> dict:
    """A tool's error for a failed lookup: the API's own error (status intact), or `message` as a 404."""
    err = lookup_error(result, message)
    return err if isinstance(err, dict) else {"error": err, "status_code": 404}


def as_error(err) -> dict:
    """A tool result for a helper's error: the upstream error as it came (dict), or {"error": message}."""
    return err if isinstance(err, dict) else {"error": err}


def _first_line(text: str) -> str:
    # A design the backend's JSON schema refuses comes back as the whole jsonschema report ("'x' does not match
    # '^#…'\n\nFailed validating 'pattern' in schema…"): its first line is the message, the rest is noise.
    return text.strip().splitlines()[0].strip() if text and text.strip() else ""


def error_text(err) -> str:
    """The API's error as one plain sentence a person can read: DRF's {"field": ["message"]} becomes
    "field: message", nested errors are walked, and long schema reports are cut to their first line. A failed save
    then says why (e.g. "pattern_info: 'https://x/logo.webp' does not match …") instead of a generic error."""
    if isinstance(err, str):
        return _first_line(err)
    if isinstance(err, list):
        return "; ".join(t for t in (error_text(e) for e in err) if t)
    if isinstance(err, dict):
        if "error" in err and len(err) <= 2 and set(err) <= {"error", "status_code"}:
            return error_text(err["error"])
        parts = []
        for key, value in err.items():
            if key == "status_code":
                continue
            text = error_text(value)
            if not text:
                continue
            parts.append(text if key in ("detail", "non_field_errors", "message", "error") else f"{key}: {text}")
        return "; ".join(parts)
    return "" if err is None else str(err)


def api_result(resp: requests.Response):
    try:
        body = resp.json()
    except ValueError:
        body = resp.text.strip() or None
    if 200 <= resp.status_code < 300:
        if isinstance(body, str):
            # Some endpoints answer a success with plain text ("Tags updated"): a success, not a parse failure.
            return {"ok": True, "message": body}
        return body if body is not None else {"success": True, "status_code": resp.status_code}
    return {
        "error": body if body is not None else f"Scanova API returned HTTP {resp.status_code}",
        "status_code": resp.status_code,
    }

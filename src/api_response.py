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


def api_result(resp: requests.Response):
    try:
        body = resp.json()
    except ValueError:
        body = resp.text.strip() or None
    if 200 <= resp.status_code < 300:
        return body if body is not None else {"success": True, "status_code": resp.status_code}
    return {
        "error": body if body is not None else f"Scanova API returned HTTP {resp.status_code}",
        "status_code": resp.status_code,
    }

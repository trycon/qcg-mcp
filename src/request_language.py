"""The caller's language, forwarded to the Scanova API as Accept-Language.

qcg-backend translates its validation messages with gettext and picks the language
from Accept-Language. An MCP client (e.g. Trycon AI's product assistant) sends the
customer's language as an ``Accept-Language`` header on its MCP HTTP request; the
server validates it here and every Scanova API call made for that tool call carries
it. No header (or nothing valid in it) sends none, so the backend uses its default.

Tool modules call ``requests`` directly in many places, so rather than thread the
value through each one, ``install()`` wraps ``requests.Session.request`` once and
adds the header to requests to the Scanova API only (never to other hosts).
"""

import re
from contextvars import ContextVar
from typing import Any, Callable

import requests

from config import SCANOVA_BASE_URL

_BASE = SCANOVA_BASE_URL.rstrip("/")
MAX_LENGTH = 200
MAX_TAGS = 10

# One entry of an Accept-Language list: a BCP 47-style tag ("de", "pt-BR", "zh-Hant-TW") or "*",
# with an optional quality ("de;q=0.8").
_ENTRY = re.compile(r"^(\*|[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*)(?:\s*;\s*q=(0(?:\.\d{0,3})?|1(?:\.0{0,3})?))?$")

_language: ContextVar[str | None] = ContextVar("scanova_accept_language", default=None)


def language_from_headers(headers: Any) -> str | None:
    """A clean Accept-Language value from request headers, or None when absent or all junk."""
    if headers is None:
        return None
    raw = headers.get("accept-language")
    if not raw or not isinstance(raw, str) or len(raw) > MAX_LENGTH:
        return None
    kept = []
    for part in raw.split(","):
        match = _ENTRY.match(part.strip())
        if match:
            tag, quality = match.groups()
            kept.append(f"{tag};q={quality}" if quality else tag)
    return ", ".join(kept[:MAX_TAGS]) or None


def run_in_language(language: str | None, fn: Callable, *args):
    """``fn(*args)`` with Scanova API calls made in it carrying ``language`` (None: no header)."""
    token = _language.set(language)
    try:
        return fn(*args)
    finally:
        _language.reset(token)


def _is_scanova(url: Any) -> bool:
    return isinstance(url, str) and (url == _BASE or url.startswith(_BASE + "/"))


_original_request = requests.Session.request


def _request_with_language(self, method, url, *args, **kwargs):
    language = _language.get()
    # Headers given positionally (args[2]) are left alone; no caller passes them that way.
    if language and len(args) < 3 and _is_scanova(url):
        headers = dict(kwargs.get("headers") or {})
        if not any(k.lower() == "accept-language" for k in headers):
            headers["Accept-Language"] = language
        kwargs["headers"] = headers
    return _original_request(self, method, url, *args, **kwargs)


def install() -> None:
    """Make every ``requests`` call to the Scanova API carry the current language. Idempotent."""
    requests.Session.request = _request_with_language

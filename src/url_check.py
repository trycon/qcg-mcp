"""Spot a malformed web link before it goes into a QR code, without changing it (E2).

"htps//www.example .com/sale" used to be turned into https://www.example.com/sale on the way, and the user never
knew their link had been changed. A link is never rewritten here: a broken one comes back as a problem with the
original and a suggested fix, so the assistant can ask the user before using the fix.
"""

import json
import re
from urllib.parse import urlsplit

_GOOD_SCHEME = re.compile(r"^https?://", re.IGNORECASE)
# A misspelt or half-typed scheme at the start: "htps//", "http:/", "https:", "htp://", "//".
_BAD_SCHEME = re.compile(r"^(h?t{0,2}p{0,2}s?)(?:[:;]/{0,3}|/{1,3})", re.IGNORECASE)
_HOST = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.[A-Za-z]{2,24}(?::\d{1,5})?$"
)


def _suggest(text: str) -> str:
    """A best guess at the link that was meant: no spaces and a proper https:// start."""
    text = re.sub(r"\s+", "", text)
    if _GOOD_SCHEME.match(text):
        return text
    bad = _BAD_SCHEME.match(text)
    return "https://" + (text[bad.end():] if bad else text)


def url_problem(url) -> dict | None:
    """None for a well-formed http(s) link; otherwise {"original", "problem", "suggested"} — the link exactly as given,
    what's wrong with it, and a fix to confirm with the user (never applied here; None when there's no safe guess)."""
    if not isinstance(url, str) or not url.strip():
        return {"original": url, "problem": "The link is empty.", "suggested": None}
    text = url.strip()
    problems = []
    if re.search(r"\s", text):
        problems.append("it contains a space")
    if not _GOOD_SCHEME.match(text):
        problems.append("its start (https://) is misspelt" if _BAD_SCHEME.match(text) else "it doesn't start with https://")
    suggested = _suggest(text)
    if not _HOST.match(urlsplit(suggested).netloc or ""):
        problems.append("the address after https:// isn't a valid domain")
        suggested = None
    if not problems:
        return None
    return {"original": url, "problem": "This link looks broken: " + ", ".join(problems) + ".", "suggested": suggested}


def info_url_problem(info) -> dict | None:
    """The url_problem of a Website URL code's info ({"type": "url", "data": {"url": …}}); None for other kinds."""
    if isinstance(info, str):
        try:
            info = json.loads(info)
        except (json.JSONDecodeError, TypeError):
            return None
    if not isinstance(info, dict) or info.get("type") != "url":
        return None
    data = info.get("data") if isinstance(info.get("data"), dict) else {}
    return url_problem(data.get("url")) if "url" in data else None


def url_problem_error(problem: dict) -> dict:
    """A tool error for a broken link: the API's field shape, with the problem beside it for the assistant to ask."""
    fix = f" Did you mean {problem['suggested']}? Ask the user before using it." if problem.get("suggested") else ""
    return {
        "error": {"info": [problem["problem"] + fix]},
        "status_code": 400,
        "url_problem": problem,
    }

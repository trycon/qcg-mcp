"""The caller's Accept-Language reaches every Scanova API call, cleaned; absent or junk sends none."""

import pytest
import requests

import mcp_http.sdk_server as sdk_server
import request_language
from config import SCANOVA_BASE_URL
from conftest import CLIENT_META, MODERN, post

_BASE = SCANOVA_BASE_URL.rstrip("/")


def _call(headers):
    h = {
        "accept": "application/json",
        "mcp-protocol-version": MODERN,
        "mcp-method": "tools/call",
        "mcp-name": "list_folders",
        "authorization": "raw-api-key",
        **headers,
    }
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_folders", "arguments": {}, "_meta": CLIENT_META}}
    return post(body, h)


@pytest.fixture
def sent(monkeypatch):
    """The headers of each outgoing HTTP request a tool call makes, by URL (nothing leaves the process)."""
    seen = {}

    def fake_request(self, method, url, *args, **kwargs):
        seen[url] = kwargs.get("headers") or {}
        resp = requests.Response()
        resp.status_code = 200
        return resp

    def tool(name, args, key):
        requests.get(f"{_BASE}/folder/", headers={"Authorization": key})
        requests.post("https://docs.example.com/mcp", json={})
        return {"results": []}

    monkeypatch.setattr(request_language, "_original_request", fake_request)
    monkeypatch.setattr(sdk_server, "execute_tool", tool)
    return seen


def test_the_callers_language_reaches_the_scanova_api_and_only_it(sent):
    assert _call({"accept-language": "de-DE, de;q=0.9, en;q=0.5"}).status_code == 200
    assert sent[f"{_BASE}/folder/"]["Accept-Language"] == "de-DE, de;q=0.9, en;q=0.5"
    assert sent[f"{_BASE}/folder/"]["Authorization"] == "raw-api-key"
    assert "Accept-Language" not in sent["https://docs.example.com/mcp"]


def test_no_header_sends_none(sent):
    assert _call({}).status_code == 200
    assert "Accept-Language" not in sent[f"{_BASE}/folder/"]


def test_an_all_junk_header_sends_none(sent):
    assert _call({"accept-language": "<script>, ../../etc"}).status_code == 200
    assert "Accept-Language" not in sent[f"{_BASE}/folder/"]


def test_the_language_does_not_leak_into_the_next_call(sent):
    _call({"accept-language": "fr"})
    _call({})
    assert "Accept-Language" not in sent[f"{_BASE}/folder/"]


class _Headers(dict):
    def get(self, key, default=None):
        return super().get(key, default)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("es", "es"),
        ("zh-Hant-TW", "zh-Hant-TW"),
        ("ar;q=1.0, *;q=0.1", "ar;q=1.0, *;q=0.1"),
        ("fr, bogus tag, de;q=0.7", "fr, de;q=0.7"),
        ("en;q=2", None),
        ("waytoolonglanguage", None),
        ("", None),
        ("de," * 150, None),  # over MAX_LENGTH
    ],
)
def test_values_are_validated(raw, expected):
    assert request_language.language_from_headers(_Headers({"accept-language": raw})) == expected


def test_at_most_max_tags_are_kept():
    raw = ", ".join(["de"] * 20)
    assert request_language.language_from_headers(_Headers({"accept-language": raw})).count("de") == request_language.MAX_TAGS


def test_absent_headers_give_none():
    assert request_language.language_from_headers(None) is None
    assert request_language.language_from_headers(_Headers()) is None

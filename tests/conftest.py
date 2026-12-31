"""Shared test helpers: drive the real server app over HTTP, as a client would.

`rpc()` replaces the old hand-rolled `protocol.handle_tool_method()`: it posts
a JSON-RPC request to `cloud_server.app` (the SDK-served endpoint) and returns
the JSON-RPC response dict. Modern (2026-07-28) requests by default; `initialize`
and `era="legacy"` use the pre-2026 handshake-era wire.
"""

import os

import pytest
from starlette.testclient import TestClient

# The suite sends hundreds of requests from one client; rate limits are tested
# separately (test_rate_limit.py) with their own limiter settings.
os.environ.setdefault("RATE_LIMIT_PER_MINUTE", "100000")
os.environ.setdefault("RATE_LIMIT_BURST", "100000")
os.environ.setdefault("ANON_RATE_LIMIT_PER_MINUTE", "100000")
# Page tools read the page block bundle bundled with the server, never the API.
os.environ.setdefault("PAGE_BLOCKS_BUNDLE_URL", "off")

MODERN = "2026-07-28"
LEGACY = "2025-06-18"
CLIENT_META = {
    "io.modelcontextprotocol/protocolVersion": MODERN,
    "io.modelcontextprotocol/clientCapabilities": {},
    "io.modelcontextprotocol/clientInfo": {"name": "tests", "version": "1"},
}

_client: TestClient | None = None


@pytest.fixture(scope="session", autouse=True)
def _http_client():
    global _client
    from cloud_server import app

    with TestClient(app) as client:
        _client = client
        yield client
    _client = None


@pytest.fixture(autouse=True)
def _no_live_categories(monkeypatch):
    """create_qr_code reads the account's categories (qr_categories) before calling the API. Tests never reach the
    real API: the list reads as unavailable unless a test sets its own."""
    import qr_categories

    qr_categories._cache.clear()
    monkeypatch.setattr(qr_categories, "_fetch", lambda api_key: {"error": "offline in tests", "status_code": 503})


@pytest.fixture(autouse=True)
def _no_live_api(monkeypatch):
    """No test reaches a real server: a request no test faked fails at once as a connection error (tools now read a
    code back after saving it, and that read must never go out). Tests fake requests.get/post/request themselves."""
    import requests

    def offline(self, request, *args, **kwargs):
        raise requests.ConnectionError(f"offline in tests: {request.method} {request.url}")

    # The transport, under every layer tests fake (requests.get/request, request_language's Session wrapper).
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", offline)


def post(body: dict, headers: dict | None = None):
    assert _client is not None
    return _client.post("/mcp", json=body, headers=headers or {})


def post_raw(content: bytes, headers: dict | None = None):
    assert _client is not None
    return _client.post("/mcp", content=content, headers={"content-type": "application/json", **(headers or {})})


def get(path: str):
    assert _client is not None
    return _client.get(path)


def rpc(method: str, body: dict | None = None, api_key: str | None = None, era: str | None = None) -> dict:
    """Send `method` with `body`'s params (and id); return the JSON-RPC response dict."""
    body = dict(body or {})
    params = dict(body.get("params") or {})
    era = era or ("legacy" if method == "initialize" else "modern")
    headers = {"accept": "application/json, text/event-stream"}
    if api_key:
        headers["authorization"] = api_key
    if era == "modern":
        params["_meta"] = {**CLIENT_META, **params.get("_meta", {})}
        headers["mcp-protocol-version"] = MODERN
        headers["mcp-method"] = method
        if method == "tools/call":
            headers["mcp-name"] = params.get("name", "")
        elif method == "resources/read":
            headers["mcp-name"] = params.get("uri", "")
    elif method == "initialize":
        params = {"protocolVersion": LEGACY, "capabilities": {}, "clientInfo": {"name": "tests", "version": "1"}, **params}
    else:
        headers["mcp-protocol-version"] = LEGACY
    message = {"jsonrpc": "2.0", "id": body.get("id", 1), "method": method}
    if params:
        message["params"] = params
    return post(message, headers).json()

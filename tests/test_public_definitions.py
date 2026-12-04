"""Tool definitions are public, like API docs; everything else needs a credential.

`initialize` and `tools/list` (with the other discovery methods in
cloud_server.PUBLIC_METHODS) answer without a credential, limited per client
IP. They return the same generic catalogue to everyone and never reach the
Scanova API, so no tool output, customer data or account-specific content can
come back through them.
"""

import pytest
from starlette.testclient import TestClient

import cloud_server
import mcp_http.sdk_server as sdk_server
from cloud_server import McpFrontMiddleware, build_app
from conftest import CLIENT_META, LEGACY, MODERN, post, rpc
from mcp_http.rate_limit import RateLimiter

WWW_AUTHENTICATE = (
    'Bearer realm="Scanova MCP", resource_metadata="https://mcp.scanova.io/.well-known/oauth-protected-resource/mcp"'
)


@pytest.fixture
def no_scanova_calls(monkeypatch):
    """Fails the test if anything would reach the Scanova API (tool execution or a raw HTTP call)."""
    import requests

    def refuse(*args, **kwargs):
        raise AssertionError("an unauthenticated request reached the Scanova API")

    monkeypatch.setattr(sdk_server, "execute_tool", refuse)
    for verb in ("get", "post", "put", "patch", "delete", "request"):
        monkeypatch.setattr(requests, verb, refuse)
    monkeypatch.setattr(requests.Session, "request", refuse)


def _legacy(method, params=None, headers=None):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, **({"params": params} if params is not None else {})}
    return post(body, {"accept": "application/json, text/event-stream", "mcp-protocol-version": LEGACY, **(headers or {})})


def _modern(method, params=None, headers=None):
    h = {"accept": "application/json", "mcp-protocol-version": MODERN, "mcp-method": method, **(headers or {})}
    return post({"jsonrpc": "2.0", "id": 1, "method": method, "params": {**(params or {}), "_meta": CLIENT_META}}, h)


# --- public: initialize and tools/list ----------------------------------------------------

def test_unauthenticated_initialize_succeeds(no_scanova_calls):
    result = rpc("initialize", {"id": 1})["result"]
    assert result["serverInfo"]["name"] == "scanova-mcp"
    assert "tools" in result["capabilities"]


def test_unauthenticated_tools_list_succeeds_on_both_eras(no_scanova_calls):
    for era in ("modern", "legacy"):
        tools = rpc("tools/list", {"id": 1}, era=era)["result"]["tools"]
        assert len(tools) > 50, era
        assert all(t["name"] and t["inputSchema"] for t in tools), era


# --- everything else still needs a credential ---------------------------------------------

def _assert_auth_error(resp):
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == WWW_AUTHENTICATE
    assert resp.json() == {"error": "unauthorized", "message": "Valid Bearer token required"}


def test_unauthenticated_tool_call_gets_the_auth_error_on_both_eras(no_scanova_calls):
    params = {"name": "list_qr_codes", "arguments": {}}
    _assert_auth_error(_legacy("tools/call", params))
    _assert_auth_error(_modern("tools/call", params, {"mcp-name": "list_qr_codes"}))


@pytest.mark.parametrize(
    "method",
    ["prompts/list", "prompts/get", "completion/complete", "logging/setLevel", "tasks/list", "sampling/createMessage", "no/such-method"],
)
def test_every_other_method_needs_a_credential(no_scanova_calls, method):
    _assert_auth_error(_legacy(method, {}))


def test_a_batch_that_hides_a_tool_call_behind_tools_list_needs_a_credential(no_scanova_calls):
    batch = [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "list_folders", "arguments": {}}},
    ]
    _assert_auth_error(post(batch, {"accept": "application/json, text/event-stream", "mcp-protocol-version": LEGACY}))


def test_public_methods_are_only_discovery():
    assert cloud_server.PUBLIC_METHODS == {
        "initialize", "server/discover", "ping", "tools/list",
        "resources/list", "resources/read", "resources/templates/list",
    }


# --- the public list is the same for everyone ----------------------------------------------

def test_the_tool_list_is_identical_without_a_credential_and_for_any_account(no_scanova_calls):
    anonymous = rpc("tools/list", {"id": 1})["result"]
    for key in ("account-a-key", "Bearer account-b-oauth-token"):
        assert rpc("tools/list", {"id": 1}, api_key=key)["result"] == anonymous, key
    for key in (None, "account-a-key"):
        assert rpc("tools/list", {"id": 1}, api_key=key, era="legacy")["result"]["tools"] == anonymous["tools"]


def test_the_tool_list_is_publicly_cacheable():
    result = rpc("tools/list", {"id": 1})["result"]
    assert result["cacheScope"] == "public"


# --- rate limit on the public paths --------------------------------------------------------

def _client(anon_per_minute: int) -> TestClient:
    app = build_app()
    front = app.app
    assert isinstance(front, McpFrontMiddleware)
    front.credential_limiter = RateLimiter(100_000)
    front.anonymous_limiter = RateLimiter(anon_per_minute)
    return TestClient(app)


INIT = {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": LEGACY, "capabilities": {}, "clientInfo": {"name": "tests", "version": "1"}},
}
HEADERS = {"accept": "application/json, text/event-stream", "mcp-protocol-version": LEGACY}


def test_unauthenticated_initialize_is_rate_limited_per_ip():
    with _client(2) as client:
        assert client.post("/mcp", json=INIT, headers=HEADERS).status_code == 200
        assert client.post("/mcp", json=INIT, headers=HEADERS).status_code == 200
        limited = client.post("/mcp", json=INIT, headers=HEADERS)
        assert limited.status_code == 429 and int(limited.headers["retry-after"]) >= 1


def test_a_made_up_forwarded_for_does_not_dodge_the_limit(monkeypatch):
    # Production: Cloudflare then the load balancer each append the address they saw.
    monkeypatch.setattr(cloud_server, "TRUSTED_PROXY_HOPS", 2)
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    with _client(2) as client:
        codes = [
            client.post("/mcp", json=body, headers={**HEADERS, "x-forwarded-for": f"10.9.9.{i}, 198.51.100.7, 172.70.1.1"}).status_code
            for i in range(3)
        ]
        assert codes == [200, 200, 429]


@pytest.mark.parametrize(
    ("hops", "forwarded", "expected"),
    [
        (2, "198.51.100.7, 172.70.1.1", "198.51.100.7"),
        (2, "6.6.6.6, 198.51.100.7, 172.70.1.1", "198.51.100.7"),
        (2, "198.51.100.7", "198.51.100.7"),
        (1, "6.6.6.6, 198.51.100.7", "198.51.100.7"),
        (0, "6.6.6.6, 198.51.100.7", "testclient"),
        (2, "", "testclient"),
    ],
)
def test_client_ip_is_the_entry_the_trusted_proxies_added(monkeypatch, hops, forwarded, expected):
    monkeypatch.setattr(cloud_server, "TRUSTED_PROXY_HOPS", hops)
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    assert cloud_server._client_ip({"type": "http", "headers": headers, "client": ("testclient", 50000)}) == expected

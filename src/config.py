import os
from pathlib import Path
from urllib.parse import urlparse

# Base URL for Scanova API
# api.scanova.io is the Management API's public name (docs' server URL);
# management.scanova.io serves the same routes but is being retired.
SCANOVA_BASE_URL = os.getenv("API_BASE_URL", "https://api.scanova.io/")


def app_base_url(api_base_url: str, explicit: str | None = None) -> str:
    """The Scanova web app's origin (no trailing slash) for the environment this server talks to.

    APP_BASE_URL wins when set. Otherwise it follows the API: api.<env>.scanova.io → app.<env>.scanova.io, so a QA
    server (API_BASE_URL=https://api.qa.scanova.io/) links to the QA app, never to production. Only an API host that
    isn't api.* (production's retired management.scanova.io) falls back to production's app.
    """
    if explicit and explicit.strip():
        return explicit.strip().rstrip("/")
    parsed = urlparse(api_base_url or "")
    host = parsed.hostname or ""
    if host.startswith("api."):
        return f"{parsed.scheme or 'https'}://app.{host[len('api.'):]}"
    return "https://app.scanova.io"


# Links to the web app in tool replies (page builder, AI Studio, "create it in the app") use this origin.
APP_BASE_URL = app_base_url(SCANOVA_BASE_URL, os.getenv("APP_BASE_URL"))

# Optional: Access token for MCP server authentication (if needed)
MCP_ACCESS_TOKEN = os.getenv("MCP_ACCESS_TOKEN")

# OAuth server URL for discovery endpoint
OAUTH_SERVER_URL = os.getenv("OAUTH_SERVER_URL", "https://qcg-api.scanova.io")

# Resource URL for lazy authentication 401 header
MCP_RESOURCE_URL = os.getenv("MCP_RESOURCE_URL", "https://mcp.scanova.io")

OPENAI_APPS_CHALLENGE = os.getenv("OPENAI_APPS_CHALLENGE")

# Global kill switch for MCP UI Elements (resources + _meta attachment).
# Per-tool enablement is separate — see mcp_http/ui_response.py:UI_ENABLED_TOOLS.
UI_ELEMENTS_ENABLED = os.getenv("UI_ELEMENTS_ENABLED", "true").strip().lower() in ("1", "true", "yes")

# CORS allowlist for the /mcp endpoint. Defaults to "*" intentionally —
# this server accepts connections from any compliant MCP/AI client, so a
# fixed origin allowlist isn't applicable. Override with a comma-separated
# list (e.g. "https://chatgpt.com,https://claude.ai") only if that ever
# changes.
_allowed_origins_raw = os.getenv("ALLOWED_ORIGINS", "*").strip()
ALLOWED_ORIGINS = (
    ["*"] if _allowed_origins_raw == "*"
    else [o.strip() for o in _allowed_origins_raw.split(",") if o.strip()]
)
# Host header values accepted when Host/Origin checks are on (i.e. when
# ALLOWED_ORIGINS is an explicit list). "host:*" allows any port.
ALLOWED_HOSTS = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "mcp.scanova.io,localhost:*,127.0.0.1:*").split(",") if h.strip()]

# Per-caller request limits on /mcp (see mcp_http/rate_limit.py). Tool calls
# are limited per credential, public discovery requests per client IP.
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "120"))
RATE_LIMIT_BURST = int(os.getenv("RATE_LIMIT_BURST", "40"))
ANON_RATE_LIMIT_PER_MINUTE = int(os.getenv("ANON_RATE_LIMIT_PER_MINUTE", "60"))
# How many proxies in front of the server append to X-Forwarded-For; the client
# IP for the per-IP limit is the entry they added, counted from the right, so a
# caller can't dodge the limit by sending its own X-Forwarded-For. Production is
# Cloudflare then the load balancer (2); QA is the load balancer alone (1,
# deploy/qa/qa.env); 0 trusts no header and uses the socket's peer address.
TRUSTED_PROXY_HOPS = int(os.getenv("TRUSTED_PROXY_HOPS", "2"))

# Scanova's QR renderer (qcg-generator): the same one downloads use. Design
# previews and scan tests render through it (design_checks.py).
QCG_GENERATOR_URL = os.getenv("QCG_GENERATOR_URL", "https://generator.scanova.io")

# Internal tools (mcp_http/internal_tools.py, e.g. lookup_customer_plan): qcg-backend's
# VPC-only internal listener (serves /internal/*, never api.scanova.io) and the
# ServiceToken key (qsvc_…) sent to it. A caller may use these tools only when its
# own credential is this same key. Unset = the tools answer "not configured".
INTERNAL_API_BASE_URL = os.getenv("INTERNAL_API_BASE_URL", "").strip()
SCANOVA_SERVICE_TOKEN = os.getenv("SCANOVA_SERVICE_TOKEN", "").strip() or None

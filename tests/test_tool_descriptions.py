"""Every tool is self-describing: a title, a toolset, and a description on every input.

Tool definitions are public (tests/test_public_definitions.py) and read by
people as well as models, so each input says what it is and where its value
comes from, e.g. "Which QR code: its qrid (from list_qr_codes)".
"""

from mcp_http.registry import list_mcp_tools
from mcp_http.toolsets import TOOLSET_META_KEY, TOOLSETS


def _properties(path, schema):
    """Every property in an input schema, nested objects and array items included."""
    for name, prop in (schema.get("properties") or {}).items():
        yield f"{path}.{name}", prop
        yield from _properties(f"{path}.{name}", prop)
        if isinstance(prop.get("items"), dict):
            yield from _properties(f"{path}.{name}[]", prop["items"])


def test_every_input_property_has_a_description():
    missing = [
        path
        for tool in list_mcp_tools()
        for path, prop in _properties(tool["name"], tool["inputSchema"])
        if not (isinstance(prop.get("description"), str) and prop["description"].strip())
    ]
    assert not missing, f"Input properties without a description: {missing}"


def test_every_tool_has_a_title_and_a_toolset():
    for tool in list_mcp_tools():
        assert isinstance(tool.get("title"), str) and tool["title"].strip(), tool["name"]
        assert tool.get("_meta", {}).get(TOOLSET_META_KEY) in TOOLSETS, tool["name"]


def test_update_qr_code_documents_country_geo_fencing():
    # QCG-18611: Geo-fencing by Countries — method + ISO country codes.
    from mcp_http.schemas import UPDATE_QR_PARAMS_SCHEMA

    config = UPDATE_QR_PARAMS_SCHEMA["properties"]["high_accuracy_geo_fencing_config"]
    assert config["properties"]["method"]["enum"] == ["radius", "country"]
    assert config["properties"]["countries"]["items"]["pattern"] == "^[A-Za-z]{2}$"
    assert config["properties"]["fallback"]["enum"] == ["message", "redirect"]

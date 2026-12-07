"""QCG-18611: update_qr_code documents the geo-fencing config (country or radius fence)."""
from mcp_http.schemas import UPDATE_QR_PARAMS_SCHEMA


def test_update_qr_code_documents_country_geo_fencing():
    config = UPDATE_QR_PARAMS_SCHEMA["properties"]["high_accuracy_geo_fencing_config"]
    assert config["properties"]["method"]["enum"] == ["radius", "country"]
    assert config["properties"]["countries"]["items"]["pattern"] == "^[A-Za-z]{2}$"
    assert config["properties"]["fallback"]["enum"] == ["message", "redirect"]

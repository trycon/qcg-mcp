"""Links to the web app follow the environment (F35): on QA they point at the QA app, never production's."""
from pathlib import Path

import config
from config import app_base_url
from mcp_http import ai_page_tools, page_tools

SRC = Path(__file__).resolve().parent.parent / "src"


def test_qa_api_gives_the_qa_app():
    assert app_base_url("https://api.qa.scanova.io/") == "https://app.qa.scanova.io"


def test_production_api_gives_the_production_app():
    assert app_base_url("https://api.scanova.io/") == "https://app.scanova.io"


def test_explicit_setting_wins_without_a_trailing_slash():
    assert app_base_url("https://api.scanova.io/", "https://app.staging.scanova.io/ ") == "https://app.staging.scanova.io"


def test_blank_setting_is_ignored():
    assert app_base_url("https://api.qa.scanova.io/", "  ") == "https://app.qa.scanova.io"


def test_qa_env_names_the_qa_app():
    env = (SRC.parent / "deploy" / "qa" / "qa.env").read_text()
    assert "APP_BASE_URL=https://app.qa.scanova.io" in env


def test_builder_and_studio_links_use_the_configured_app():
    assert page_tools.BUILDER_URL == config.APP_BASE_URL + "/qr/{qrid}/landing"
    assert ai_page_tools.STUDIO_URL == config.APP_BASE_URL + "/qr/{qrid}/ai"


def test_no_hard_coded_app_url_left_in_src():
    hits = [str(p.relative_to(SRC)) for p in SRC.rglob("*.py") if "https://app.scanova.io" in p.read_text()]
    assert hits == ["config.py"]

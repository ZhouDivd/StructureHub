"""Unit tests validating the Antigravity ``structai-hub`` plugin bundle and installer."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_DIR = REPO_ROOT / "plugin" / "structai-hub"
INSTALLER_PATH = REPO_ROOT / "scripts" / "install-plugin.ps1"

ALLOWED_PLUGIN_JSON_KEYS = {
    "name",
    "displayName",
    "version",
    "description",
    "logo",
    "suggestedPrompts",
}

EXPECTED_FIRST_PROMPT = "把 Rhino 当前模型推到 ETABS 计算，挑最不利节点做 Abaqus 校核并出计算书"

EXPECTED_MCP_TOOLS = (
    "project_status",
    "rhino_export_usm",
    "usm_validate",
    "etabs_push",
    "etabs_run_and_pull",
    "viewer_open",
    "viewer_render",
    "viewer_get_pick",
    "node_handoff",
    "abaqus_node_run",
    "code_check",
    "build_report",
)


def test_plugin_json_schema_and_prompts() -> None:
    manifest_path = PLUGIN_DIR / "plugin.json"
    assert manifest_path.is_file(), f"Missing {manifest_path}"

    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert set(data.keys()) <= ALLOWED_PLUGIN_JSON_KEYS
    assert set(data.keys()) == ALLOWED_PLUGIN_JSON_KEYS

    assert data["name"] == "structai-hub"
    assert data["displayName"] == "StructAI Hub"
    assert data["version"] == "1.0.0"
    assert isinstance(data["description"], str) and len(data["description"].strip()) > 20
    assert data["logo"] == "assets/logo.svg"
    assert (PLUGIN_DIR / data["logo"]).is_file()

    prompts = data["suggestedPrompts"]
    assert isinstance(prompts, list)
    assert len(prompts) == 3
    assert all(isinstance(p, str) and p.strip() for p in prompts)
    assert prompts[0] == EXPECTED_FIRST_PROMPT


def test_mcp_config_json_valid() -> None:
    mcp_path = PLUGIN_DIR / "mcp_config.json"
    assert mcp_path.is_file(), f"Missing {mcp_path}"

    data = json.loads(mcp_path.read_text(encoding="utf-8"))
    servers = data.get("mcpServers")
    assert isinstance(servers, dict)
    assert "structai-hub" in servers

    entry = servers["structai-hub"]
    assert isinstance(entry["command"], str) and entry["command"].endswith("python.exe")
    assert entry["args"] == ["-m", "structai.mcp_server"]
    assert entry["env"] == {
        "QT_QPA_PLATFORM": "offscreen",
        "PYTHONIOENCODING": "utf-8",
    }


def test_agents_rules_plain_markdown_and_invariants() -> None:
    rules_path = PLUGIN_DIR / "rules" / "AGENTS.md"
    assert rules_path.is_file(), f"Missing {rules_path}"

    text = rules_path.read_text(encoding="utf-8")
    assert not text.lstrip().startswith("---"), "rules/AGENTS.md must NOT contain YAML frontmatter"

    for token in (
        "kN_m_C",
        r"C:\Temp\structai_run",
        r"C:\Temp\structai_abaqus",
        "0.5%",
        "single_line_contours=True",
        'background_color="white"',
        "msyh.ttc",
        "abq2025 cae noGUI",
    ):
        assert token in text, f"Expected invariant token {token!r} in rules/AGENTS.md"


def test_skill_md_frontmatter_and_twelve_tools() -> None:
    skill_path = PLUGIN_DIR / "skills" / "structai-workflow" / "SKILL.md"
    assert skill_path.is_file(), f"Missing {skill_path}"

    text = skill_path.read_text(encoding="utf-8")
    match = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", text, flags=re.DOTALL)
    assert match is not None, "SKILL.md must begin with valid YAML frontmatter"

    frontmatter = match.group(1)
    assert re.search(r"^name:\s*structai-workflow\s*$", frontmatter, flags=re.MULTILINE)
    assert re.search(r"^description:\s*\S.+", frontmatter, flags=re.MULTILINE)

    for tool_name in EXPECTED_MCP_TOOLS:
        assert tool_name in text, f"Tool {tool_name!r} missing from SKILL.md"

    assert "rhino-ai" in text
    assert "csi-etabs" in text


def test_logo_svg_valid_xml_and_dimensions() -> None:
    logo_path = PLUGIN_DIR / "assets" / "logo.svg"
    assert logo_path.is_file(), f"Missing {logo_path}"

    root = ET.fromstring(logo_path.read_text(encoding="utf-8"))
    assert root.tag.endswith("svg")
    assert root.attrib.get("viewBox") == "0 0 128 128"
    assert root.attrib.get("width") == "128"
    assert root.attrib.get("height") == "128"


def test_readme_and_installer_script_exist() -> None:
    readme_path = PLUGIN_DIR / "README.md"
    assert readme_path.is_file(), f"Missing {readme_path}"
    assert "structai-hub" in readme_path.read_text(encoding="utf-8")

    assert INSTALLER_PATH.is_file(), f"Missing {INSTALLER_PATH}"
    installer_text = INSTALLER_PATH.read_text(encoding="utf-8")
    for required in (
        "structai-hub",
        "mcp_config.json",
        "Zone.Identifier",
        "[StructAI Hub](customization://structai-hub)",
    ):
        assert required in installer_text, f"Expected {required!r} in install-plugin.ps1"

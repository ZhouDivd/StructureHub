# StructAI Hub Antigravity Plugin

Antigravity plugin bundle for **StructAI Hub** — the cross-software structural engineering workbench connecting **Rhino 9 / Grasshopper 1**, **ETABS 22**, **VTK / PyVista**, **Abaqus 2025**, **GB 50017 / GB 50011 / GB 50010** code checks, and automated **Word (`.docx`) / Markdown** calculation book generation.

## Included Bundle Contents

- `plugin.json`: Antigravity plugin manifest (`structai-hub`, v1.0.0) with logo and starter prompts.
- `mcp_config.json`: Stdio MCP server registration (`structai-hub` -> `python -m structai.mcp_server`).
- `rules/AGENTS.md`: Mandatory engineering invariants (USM `kN_m_C` units, CSI right-handed local axes, pure-ASCII staging directories `C:\Temp\structai_run` & `C:\Temp\structai_abaqus`, ETABS COM single-thread safety, Abaqus headless execution + `< 0.5%` equilibrium residual, white-background single-line VTK figures).
- `skills/structai-workflow/SKILL.md`: End-to-end orchestration playbook covering all 12 `structai-mcp` tools (`project_status`, `rhino_export_usm`, `usm_validate`, `etabs_push`, `etabs_run_and_pull`, `viewer_open`, `viewer_render`, `viewer_get_pick`, `node_handoff`, `abaqus_node_run`, `code_check`, `build_report`) and cooperation with `rhino-ai` / `csi-etabs`.
- `assets/logo.svg`: 128×128 transparent-background vector emblem.

## Installation

Run the repository PowerShell installer from the repo root:

```powershell
.\scripts\install-plugin.ps1
```

The installer copies this bundle to `%USERPROFILE%\.gemini\config\plugins\structai-hub`, resolves the local `.venv\Scripts\python.exe` path in the installed `mcp_config.json`, unblocks copied files (`Zone.Identifier`), and leaves `~/.gemini/config/config.json` untouched.

After installation, open `[StructAI Hub](customization://structai-hub)` in Antigravity Customizations to enable the plugin.

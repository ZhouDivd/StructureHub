---
name: structai-workflow
description: End-to-end structural engineering orchestration playbook for StructAI Hub: Rhino 9 / Grasshopper 1 modeling -> USM validation -> ETABS 22 global analysis -> VTK 3D post-processing & picking -> Abaqus 2025 headless joint FEA -> GB 50017/50011/50010 code checking & Word/Markdown calculation book generation. Activate whenever the user runs a cross-software structural modeling, analysis, joint FEA, code check, or calculation report workflow.
---

# StructAI Hub Orchestration Workflow

This skill orchestrates the 12 high-level tools exposed by the `structai-hub` MCP server (`structai-mcp`), cooperating with `rhino-ai` (Rhino 9 / Grasshopper 1) and `csi-etabs` (supplementary ETABS inspection).

## 1. Tool Inventory (12 `structai-mcp` Tools)

| Stage | Tool | Purpose |
| :--- | :--- | :--- |
| **Preflight** | `project_status` | Inspect ETABS 22, Abaqus 2025, `StructAI.Rhino.dll`, `StructAI.Grasshopper.gha`, active USM/VTU/report paths, and viewer IPC state. |
| **Modeling -> USM** | `rhino_export_usm` | Stage `StructAI.Core.dll` & `StructAI.Rhino.dll` into `C:\Temp\structai_run\rhino_bin\<hash>` and emit a reflection C# script for `rhino-ai` `run_csharp` to export `__rhino_doc__` to USM JSON. |
| **Validation** | `usm_validate` | Validate a USM JSON file against `usm.schema.json`, `kN_m_C` units, CSI local axes, connectivity, and basic load/support sanity. |
| **Global FEA** | `etabs_push` | Push a validated USM JSON into ETABS 22 via `structai-etabs.exe` (serialized file lock, pure-ASCII staging in `C:\Temp\structai_run`). |
| **Global FEA** | `etabs_run_and_pull` | Run ETABS 22 static/modal analysis in `C:\Temp\structai_run` and pull displacements, reactions, modal results, and member forces back into a results USM JSON. |
| **VTK Viewer** | `viewer_open` | Launch or attach the interactive PySide6 + VTK/PyVista 3D post-processing viewer with local IPC enabled for picking. |
| **VTK Viewer** | `viewer_render` | Offscreen render PNG views or modal MP4 animations (`model`, `deformed`, `force_diagram`, `modal`, `utilization`), supporting `single_line_contours=True`, `background_color="white"`, and `.vtu` submodel overlay. |
| **VTK Viewer** | `viewer_get_pick` | Read the latest interactively picked `member`, `area`, or `node` ID from the running VTK viewer IPC state. |
| **Joint FEA** | `node_handoff` | Extract connected members and governing load combinations for a target joint, convert `kN-m` -> `N-mm`, transform into joint-local axes, and check free-joint equilibrium residual (`< 0.5%`). |
| **Joint FEA** | `abaqus_node_run` | Generate Python 3.10.5 stdlib-only Abaqus script (`welded_hollow_sphere`, `tubular_ch_brace`, or `beam_column_box`), execute `abq2025 cae noGUI=...` in `C:\Temp\structai_abaqus`, export ODB to `.vtu`, and evaluate JGJ 7-2010 checks. |
| **Code Check** | `code_check` | Run GB 50017-2017 (steel strength, stability, slenderness), GB 50011 (period ratio, story drift, torsion ratio), and GB 50010 (RC member design) checks on the results USM JSON. |
| **Report** | `build_report` | Generate the formatted Word (`.docx`) and Markdown calculation book embedding white-background VTK figures, code check tables, and Abaqus joint FEA results. |

## 2. End-to-End Pipeline ("Rhino -> ETABS -> VTK -> Abaqus -> Code Check -> Report")

Execute stages sequentially; never fire concurrent ETABS mutations.

### Step 1: Preflight & Rhino Grounding
1. Call `project_status` to confirm `etabs_available`, `abaqus_available`, `rhino_dll_built`, and `gh_plugin_installed`.
2. Call `rhino-ai` `list_slots` and `get_context` to verify the active Rhino 9 document (or open Grasshopper 1 canvas if parametric).

### Step 2: Model Export & USM Validation
- **From Rhino 9 geometry**:
  1. Call `rhino_export_usm` to obtain the staged C# script and target USM JSON path.
  2. Execute that script via `rhino-ai` `run_csharp` (uses injected `__rhino_doc__`).
  3. Call `usm_validate` on the exported USM JSON and fix any disconnected joints, missing sections/materials, or boundary errors before pushing.
- **From Grasshopper 1 (`StructAI.Grasshopper`)**:
  - Use `rhino-ai` `g1_get_canvas_graph`, `g1_apply_graph`, and `g1_solve_graph` to drive parametric frame/grid components, bake/export USM, and validate with `usm_validate`.

### Step 3: ETABS 22 Global Analysis
1. Call `etabs_push` with the validated USM JSON path.
2. Call `etabs_run_and_pull` to run the solver under `C:\Temp\structai_run` and write the results USM JSON + `.edb` copy to `output/`.
3. If supplementary ETABS design/table queries are needed via `csi-etabs`, execute them **after** `etabs_run_and_pull` finishes (never in parallel).

### Step 4: VTK 3D Post-Processing & Critical Joint Selection
1. Use `viewer_render` to export report-ready white-background figures (`background_color="white"`, `single_line_contours=True` for `deformed`, `modal`, `utilization`, and `force_diagram` modes).
2. For interactive inspection, call `viewer_open`, let the user click a joint or member, and call `viewer_get_pick` to retrieve the selected `node` / `member` ID.
3. For automated critical-joint selection, pick the highest-utilization or governing-force joint from the ETABS results / `code_check` summary.

### Step 5: Global-to-Local Handoff & Abaqus 2025 Headless Joint FEA
1. Call `node_handoff` for the chosen joint ID and governing load case/combination.
2. Inspect the reported equilibrium residual on free joints; **require residual `< 0.5%`** before proceeding.
3. Call `abaqus_node_run` to generate and run the Abaqus 2025 headless job (`abq2025 cae noGUI=...`) in `C:\Temp\structai_abaqus`, export `.vtu`, and compute JGJ 7-2010 capacity comparisons.
4. Optionally call `viewer_render` (or `viewer_open`) with the generated `.vtu` submodel path to render the global-local stress contour overlay (`background_color="white"`).

### Step 6: GB Code Check & Calculation Book
1. Call `code_check` on the results USM JSON to evaluate GB 50017-2017, GB 50011, and GB 50010 compliance.
2. Call `build_report` passing the USM results, code check output, Abaqus joint summary, and white-background VTK PNGs to produce the final `.docx` and `.md` calculation book.

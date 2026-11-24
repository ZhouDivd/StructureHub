# StructAI Hub Engineering Rules

Follow these mandatory invariants on every StructAI Hub structural engineering task across Rhino 9, Grasshopper 1, ETABS 22, VTK/PyVista, Abaqus 2025, GB code checking, and report generation.

## 1. Unified Units (USM `kN_m_C`) & CSI Right-Handed Local Axes

- **USM & ETABS Units (`kN_m_C`)**: All Unified Structural Model (`usm.schema.json`) data and ETABS 22 OAPI calls strictly use SI engineering units: force in `kN`, length in `m`, moment/torque in `kN*m`, stress/modulus/area load in `kPa` (`kN/m^2`), line load in `kN/m`, and temperature in `degC`.
- **Abaqus Boundary Conversion**: Convert at the Abaqus adapter boundary to `N - mm - MPa - tonne` (`m -> *1000 mm`, `kN -> *1000 N`, `kN*m -> *1e6 N*mm`, `kPa -> *1e-3 MPa`, unit weight `kN/m^3 -> gamma / g * 1e-12 tonne/mm^3`).
- **Global & CSI Local Axes**:
  - Global coordinates are right-handed Z-up (`+X`, `+Y` horizontal; `+Z` vertical upward; gravity `-Z`).
  - Member local 1-axis runs from start to end (`e1 = (P_j - P_i) / ||P_j - P_i||`).
  - Local axes obey the CSI right-handed rule `e1 x e2 = e3` with section roll angle `beta` (degrees, right-hand rule around `e1`).
  - Rectangular section dimensions in ETABS (`PropFrame.SetRectangle`) map `T3` to depth along local 2-axis (`h`) and `T2` to width along local 3-axis (`b`).
- **Force & DOF Sign Conventions**:
  - Axial force `P > 0` indicates tension and `P < 0` indicates compression.
  - Joint restraint and member end-release 6-DOF arrays strictly follow `[U1, U2, U3, R1, R2, R3]`.

## 2. Pure-ASCII Solver Staging Directories

- Never launch ETABS 22 or Abaqus 2025 directly inside project directories containing Chinese or other non-ASCII characters.
- Stage Rhino/ETABS assemblies and `.edb` solver runs under `C:\Temp\structai_run`.
- Stage Abaqus 2025 headless scripts, `.inp`, `.odb`, and `.vtu` extraction under `C:\Temp\structai_abaqus`.
- Copy solved `.edb`, `.odb`, `.vtu`, and summary JSON files back to the workspace `output/` directory once the solver exits.

## 3. ETABS COM Single-Thread Safety

- Attach to the running ETABS 22 instance via `structai-etabs` (`structai-etabs.exe`) with its file lock (`stdin=DEVNULL` subprocess boundary).
- **Never run concurrent ETABS COM mutations**: serialize all `etabs_push`, `etabs_run_and_pull`, and any supplementary `csi-etabs` MCP queries. Wait for one ETABS operation to complete before starting the next.

## 4. Abaqus 2025 Headless Execution & Handoff Equilibrium

- Execute Abaqus 2025 **only** in headless batch mode (`abq2025 cae noGUI=...`); never spawn the interactive Abaqus CAE GUI for automated workflows.
- Generated Abaqus CAE/ODB scripts must use **Python 3.10.5 stdlib-only** (plus Abaqus built-in `abaqus`, `odbAccess`, `part`, `mesh`, etc.) — never import `numpy`, `pydantic`, `vtk`, or other external packages inside Abaqus Python.
- Before calling `abaqus_node_run`, run `node_handoff` and verify that the global-to-local nodal equilibrium residual on free joints is `< 0.5%`. Stop and diagnose axis/force/support mismatches if the residual is `>= 0.5%`.

## 5. Post-Processing, Rendering & Reporting Conventions

- Enable single-line contours (`single_line_contours=True`) for `deformed`, `modal`, `utilization`, and `force_diagram` views so structural frames remain sharp and legible.
- Use a white canvas (`background_color="white"`) for all figures embedded into Word (`.docx`) and Markdown calculation books.
- Render CJK title banners with Pillow using `msyh.ttc` (Microsoft YaHei) so Chinese characters never render as missing-glyph boxes.
- For stdio MCP servers, never write diagnostics to `stdout` — reserve `stdout` exclusively for FastMCP transport and route all logs to `sys.stderr`.

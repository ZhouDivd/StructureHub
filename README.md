# StructAI Hub

以 **Rhino 9 / Grasshopper (C#)** 为唯一建模前端、**ETABS 22 (C# 强类型 OAPI)** 做整体结构分析、**Abaqus 2025 (Python Headless)** 做关键节点精细分析、**VTK / PyVista (Python)** 做统一三维后处理、**Antigravity AI + MCP** 统一调度的跨软件结构工程中台。

## 工程目录
- `schemas/`：跨语言统一结构模型契约（`usm.schema.json`）
- `docs/`：开发计划（`PROJECT_PLAN.md`）与工程约定（`CONVENTIONS.md`）
- `dotnet/`：C# 强类型核心库与适配器（`StructAI.Core`、`StructAI.Etabs`、`StructAI.Tests`）
- `python/`：Python `structai` 核心包、VTK 查看器、Abaqus 节点下传、规范校核与 MCP 层
- `examples/`：标准工程 USM / Rhino 样例模型

## 快速验证（Phase 0 / M0）
```powershell
# 1. 构建并运行 C# 单元测试
dotnet build StructAI.sln
dotnet test StructAI.sln

# 2. 运行 Python 单元测试与代码检查
cd python
.\.venv\Scripts\pytest.exe -v
.\.venv\Scripts\ruff.exe check src tests
```

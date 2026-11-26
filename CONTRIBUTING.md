# 参与贡献 / Contributing to StructAI Hub

感谢你对 **StructAI Hub (`StructureHub`)** 的关注与支持！欢迎通过 Issue 或 Pull Request 参与改进。

## 开发环境要求

- **.NET SDK**：`.NET 8`（`StructAI.Core` / `StructAI.Etabs` / `StructAI.Tests`）与 `.NET 10`（`StructAI.Rhino` / `StructAI.Grasshopper`）
- **Python**：`>= 3.11`（推荐使用仓库 `python/.venv` 虚拟环境）
- **可选商业软件**（仅运行实机集成链路时需要）：
  - Rhino 9 & Grasshopper 1
  - CSI ETABS 22 (`ETABSv1.dll`)
  - Abaqus 2025 (`abq2025`)

## 本地离线测试（无需商业软件）

在提交 PR 前，请确保离线单元测试全部通过：

```powershell
# 1. Python 离线单元测试（排除 live / integration 用例）
cd python
.\.venv\Scripts\pytest.exe tests -m "not live and not integration" -q

# 2. 代码风格检查（可选）
.\.venv\Scripts\ruff.exe check src tests
```

如果本机同时安装了 ETABS 22，请在仓库根目录执行 C# 测试：

```powershell
dotnet test StructAI.sln --configuration Release
```

## 工程约定（必读）

1. **统一结构模型契约（USM）**：跨语言数据结构唯一事实源为 [schemas/usm.schema.json](schemas/usm.schema.json)，严格使用 SI 工程单位 `kN - m - °C`（详阅 [docs/CONVENTIONS.md](docs/CONVENTIONS.md)）。
2. **Abaqus 边界换算与无头兼容性**：Abaqus Python 脚本在适配器边界转换为 `N - mm - MPa - tonne`，生成脚本必须仅使用 Abaqus 内置 Python 3.10.5 标准库，禁止引入外部第三方包。
3. **纯 ASCII 求解暂存目录**：ETABS 22 与 Abaqus 2025 批处理路径应保持纯 ASCII（如 `C:\Temp\structai_run`、`C:\Temp\structai_abaqus`），避免中文路径引发求解器异常。
4. **插件与路径卫生**：提交代码前请确认未将本地 `.venv` 绝对路径、`.edb`/`.odb`/`.cae` 模型缓存或 `output/` 目录提交进版本库。

## Pull Request 流程

1. Fork 本仓库并基于 `main` 创建功能分支（如 `feat/xxx` 或 `fix/xxx`）。
2. 补充或更新对应的单元测试。
3. 保证离线测试通过且无无关大文件改动后，发起 Pull Request。

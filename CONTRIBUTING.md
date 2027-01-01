# 参与贡献

[English](CONTRIBUTING.en.md) | 简体中文

感谢参与改进墨迹工坊 InkCraft。提交 Issue 或 Pull Request 前请先阅读本指南。

## 提问与反馈

- **Bug**：先看[常见问题](docs/troubleshooting.md)。仍未解决时，按[反馈问题](docs/troubleshooting.md#6-反馈问题)提交，其中列出了提交步骤、各类问题要附的材料和隐私注意事项。
- **功能建议**：说明使用场景与期望效果，尽量附示意图或样例文档。
- **安全问题**：请不要公开提交，按[安全策略](SECURITY.md)私下报告。

## 可以参与的方式

不写代码也可以参与：

- **真机与 Windows 实测**：写字机控制、Windows 脚本和扫描件识别还缺少真实设备上的验证，待验证的项目见[尚未验证与已知限制](docs/architecture.md#11-尚未验证与已知限制)。
  测试后请提交 Issue，写明设备、步骤和结果，正常工作的结果同样有用。在真实写字机上测试前，先阅读[写字机连接与控制](docs/machine_control.md)。
- **补充 Issue**：在已有的 Issue 中说明你能否重现，或补充更简单的重现步骤。
- **文档**：改正错误、补充说明或改进英文翻译，见[修改文档](#修改文档)。
- **代码**：修复 Bug 可以直接提交 Pull Request。新功能、较大的重构或文件格式与接口的改动，请先提交 Issue 说明方案，商定后再动手，以免做完后无法合并。

## 开发环境

按[安装与启动](docs/getting_started.md#2-安装)安装依赖。`uv sync` 已包含测试所需的包；用 `pip` 安装时，还需执行：

```bash
pip install pytest pytest-asyncio httpx
```

开发时前后端分别启动，修改代码后自动重新加载。在一个终端中启动后端：

```bash
uv run uvicorn inkcraft.api.app:create_app --factory --reload --host 127.0.0.1 --port 8765
```

在另一个终端中启动前端，然后打开终端中显示的地址；`/api` 与 `/ws` 会转发到 8765 端口：

```bash
npm --prefix frontend run dev
```

不需要真实写字机：在「写字机」面板的串口列表中选择「仿真机」。

### 目录结构

| 目录 | 内容 |
| --- | --- |
| `backend/inkcraft/` | FastAPI 后端 |
| `frontend/` | React 18 + TypeScript + Vite 工作台 |
| `packages/hwfont_sdk/` | `.hwfont` 的读写与校验，后端与字库构建共用 |
| `colab_builder/` | 笔迹字库构建：`hwbuilder/` 为流程与命令行，`notebooks/` 为 Colab Notebook |
| `config/` | 内置机台档案与 MinerU 配置模板 |
| `fonts/` | 内置演示字库 |
| `scripts/` | OpenAPI 导出、演示字库生成、MinerU 显存压测、Windows 打包、官网推送 |
| `windows/` | Windows 安装与启动脚本 |
| `docs/` | 文档，英文版在 `docs/en/` |
| `tests/` | 单元测试、快照回归与仿真机集成测试 |

各模块的职责见[功能梳理](docs/FEATURES.md)，设计约定见[架构说明](docs/architecture.md)。

## 提交前检查

后端测试：

```bash
uv run pytest
```

接口定义与代码一致：

```bash
uv run python scripts/export_openapi.py --check
```

前端类型、测试与构建，在 `frontend/` 目录下执行：

```bash
npm run gen:api:check && npm run typecheck && npm test && npm run test:node && npm run build
```

测试使用仿真机与合成样例，不需要写字机、GPU 或已构建的前端。依赖本地样例 PDF 的 5 项用例会自动跳过；没有安装 `ocr` 可选组件时，另有 3 项跳过。
`npm test` 用 Vitest 运行 `src/` 下的测试。`npm run test:node` 用 Node 自带的测试工具运行 `tests/` 下的测试，需要 Node 22.18 或更高版本；CI 目前不运行这一项。

以上检查会在 Pull Request 上由 GitHub Actions 自动执行（Python 3.11 与 3.13）。

- 修改了 API 模型或路由时，运行 `uv run python scripts/export_openapi.py` 更新 `docs/openapi.json`，再在 `frontend/` 下运行 `npm run gen:api` 重新生成 `src/api/schema.d.ts`（不要手改）。
- 返回 JSON 的新路由要在 `backend/inkcraft/api/responses.py` 定义响应模型，并写进路由的 `responses=`；测试会核对实际返回与模型是否一致。WebSocket 消息不在 OpenAPI 中，其类型仍在 `frontend/src/api/domain/machine.ts` 手工维护。
- 改动内置字形后，运行 `uv run python scripts/generate_demo_writers.py` 重新生成演示字库。
- 有意改动公式排版、图表绘制或演示字库时，运行 `INKCRAFT_UPDATE_GOLDEN=1 uv run pytest tests/unit/test_formula_golden.py tests/unit/test_chart_golden.py` 更新快照，并在浏览器中打开 `tests/golden/formulas.svg` 与 `charts.svg` 目检。
- `tests/golden/horizontal_layouts.json` 记录横排结果，用于确认改动没有影响横排；没有打算改变横排效果时，不要更新它。
- 新功能与 Bug 修复请附带测试；涉及 GRBL 行为的改动请在 `MockGrblTransport` 上覆盖。
- 涉及真实运动的改动（坐标映射、抬落笔、急停、续写）请在描述中写明已在哪台机器上实测。

### 修改文档

用户能看到的改动，须同时更新对应的文档和 `CHANGELOG.md` 的「未发布」一节，并同步英文版；更新日志只有中文。写法和术语以[文档规范](docs/README.md#文档规范)为准，
`tests/unit/test_docs.py` 会检查链接、标题层级、代码块和索引，以及中英文结构是否一致。不会写中文时，在 PR 中说明，由维护者补上中文版。

## 发版

1. 用下方的命令把内置的线路清单换成官网上最新的（取不到时沿用原来的），更新版本号（`backend/inkcraft/__init__.py`、`backend/pyproject.toml`、`frontend/package.json`）与 `CHANGELOG.md`，运行 `uv lock` 和 `npm --prefix frontend install --package-lock-only` 更新两个锁文件，重新导出 OpenAPI，合并到 `main`。
2. 在 GitHub 上发布标签为 `v版本号` 的 Release，说明写在正文中：用户更新前会看到这段内容，更新后则看到 `CHANGELOG.md` 中对应版本的一节。用「### 新增」「### 变更」「### 修复」「### 安全」作小标题，更新窗口会据此分类和计数。
3. 「发布安装包」工作流随后构建 `inkcraft-windows-portable.zip` 并上传到该 Release。没有这个附件，已安装的程序只能提示新版本，不能自动更新。
4. 正式版随后以 `inkcraft-版本号-windows-portable.zip` 为名推送到官网。这一步失败不影响发版，在 Actions 中手动运行「补推官网」工作流并填写标签，即可再推一次；预发布版改为正式版后，也这样补推。

```bash
uv run python backend/inkcraft/update/lines.py --from https://www.muyangplus.top/dl/lines.json backend/inkcraft/update/lines.json
```

推送官网需要三个仓库 Secret：`DOWNLOADS_URL`（后台接口地址，末尾不带 `/`）、`DOWNLOADS_TOKEN`（推送凭据）和 `DOWNLOADS_SIGNING_KEY`（签名私钥）。接口地址不要写进代码、工作流或 Pull Request。
同一版本推送到官网后，不要再更换 Release 上的安装包：官网不会用同一版本号替换文件，两边不一致时，程序会丢弃从官网下载的安装包，改从 GitHub 下载。

勾选为预发布（pre-release）的版本，只提供给在设置中选择了「包括预发布版」的用户。
`启动墨迹工坊.bat` 在更新过程中正在运行，因此不会被更新；启动逻辑请写在 `windows/start_windows.ps1` 中。

## 代码约定

- Python ≥ 3.11，类型标注完整；模块分层：`api → core / layout / gcode / grbl / machine → hwfont_sdk`，下层不得导入 `inkcraft.api.app`。
- 排版与预览统一使用 **纸面坐标**（mm，左上原点，y 向下），机器坐标只在 `inkcraft.machine.geometry` 中换算。
- 用户可见文案使用简体中文；代码注释与标识符使用英文。
- 不提交以下内容：第三方商业软件及其授权文件、个人手稿扫描件、训练产物、`data/`、`dist/`、`.env`。

## 提交信息与 Pull Request

1. Fork 本仓库，从最新的 `main` 新建分支，名称用 `fix/` 或 `feat/` 开头，例如 `fix/table-missing-glyph`。
2. 完成改动，附上测试，并同步文档和更新日志。
3. 运行[提交前检查](#提交前检查)，推送到自己的 Fork。
4. 向 `main` 提交 Pull Request，按模板填写。还没有完成时，先标为草稿（Draft）。
5. 自动检查未通过时，查看日志并在同一分支上继续提交。按审查意见修改时也是如此，不必新开 Pull Request。

提交时请遵守以下约定：

- 每个提交聚焦一件事，提交信息用中文简述「做了什么、为什么」，例如 `修复：步进Z轴抬笔方向判断`。
- 建议使用 SSH/GPG 签名提交（`git commit -S`）。
- 每个 PR 只解决一个问题，不夹带无关的格式化或重构。
- PR 描述包含：改动概要、测试方式、截图（UI 改动）、关联 Issue（写 `Fixes #编号`，合并后会自动关闭该 Issue）。
- 可以使用 AI 工具，但提交前须自己读懂并测试全部改动，没有实测的部分要写明。
- 提交即表示你同意以 [Apache License 2.0](LICENSE) 授权你的贡献。

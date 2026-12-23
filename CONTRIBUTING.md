# 参与贡献

感谢参与改进墨迹工坊 InkCraft。提交 Issue 或 Pull Request 前请先阅读本指南。

## 提问与反馈

- **Bug**：在 [Issues](https://github.com/muyangplus/inkcraft/issues) 中描述复现步骤、期望结果与实际结果，
  并附上诊断信息（工作台「设置 → 复制诊断信息」）、写字机型号与固件（可在连接后访问 `/api/v1/machine/grbl-settings` 获取 `$$` 参数）。
- **功能建议**：说明使用场景与期望效果，尽量附示意图或样例文档。
- **安全问题**：请不要公开提交，按 [SECURITY.md](SECURITY.md) 私下报告。

## 开发环境

```bash
# Python workspace（hwfont_sdk / backend / colab_builder）
uv sync
# 或：python3 -m venv .venv && .venv/bin/pip install -e packages/hwfont_sdk -e backend -e colab_builder pytest pytest-asyncio httpx

# 前端
cd frontend && npm install && cd ..

# 启动（无需真实写字机：在「设置」中开启 GRBL 仿真模式）
uv run python -m inkcraft
```

前后端联调：

```bash
uv run uvicorn inkcraft.api.app:create_app --factory --reload --port 8765
```

```bash
cd frontend && npm run dev
```

## 提交前检查

```bash
uv run pytest
```

```bash
uv run python scripts/export_openapi.py --check
```

```bash
cd frontend && npm run gen:api:check && npm run typecheck && npm test && npm run test:node && npm run build
```

`npm test` 用 Vitest 运行 `src/` 下的测试。`npm run test:node` 用 Node 自带的测试工具运行 `tests/` 下的测试，需要 Node 22.18 或更高版本；CI 目前不运行这一项。

以上检查会在 Pull Request 上由 GitHub Actions 自动执行（Python 3.11 与 3.13）。

- 修改了 API 模型或路由时，运行 `uv run python scripts/export_openapi.py` 更新 `docs/openapi.json`，再在 `frontend/` 下运行 `npm run gen:api` 重新生成 `src/api/schema.d.ts`（不要手改）。
- 返回 JSON 的新路由要在 `backend/inkcraft/api/responses.py` 定义响应模型，并写进路由的 `responses=`；测试会核对实际返回与模型是否一致。WebSocket 消息不在 OpenAPI 中，其类型仍在 `frontend/src/api/domain/machine.ts` 手工维护。
- 有意改动公式排版、图表绘制或演示字库时，运行 `INKCRAFT_UPDATE_GOLDEN=1 uv run pytest tests/unit/test_formula_golden.py tests/unit/test_chart_golden.py` 更新快照，并在浏览器中打开 `tests/golden/formulas.svg` 与 `charts.svg` 目检。
- `tests/golden/horizontal_layouts.json` 记录横排结果，用于确认改动没有影响横排；没有打算改变横排效果时，不要更新它。
- 新功能与 Bug 修复请附带测试；涉及 GRBL 行为的改动请在 `MockGrblTransport` 上覆盖。
- 涉及真实运动的改动（坐标映射、抬落笔、急停、续写）请在描述中写明已在哪台机器上实测。

## 发版

1. 更新版本号（`backend/inkcraft/__init__.py`、`backend/pyproject.toml`、`frontend/package.json`）与 `CHANGELOG.md`，重新导出 OpenAPI，合并到 `main`。
2. 在 GitHub 上发布标签为 `v版本号` 的 Release，说明写在正文中：用户更新前会看到这段内容，更新后则看到 `CHANGELOG.md` 中对应版本的一节。用「### 新增」「### 变更」「### 修复」「### 安全」作小标题，更新窗口会据此分类和计数。
3. 「发布安装包」工作流随后构建 `inkcraft-windows-portable.zip` 并上传到该 Release。没有这个附件，已安装的程序只能提示新版本，不能自动更新。

勾选为预发布（pre-release）的版本，只提供给在设置中选择了「包括预发布版」的用户。
`启动墨迹工坊.bat` 在更新过程中正在运行，因此不会被更新；启动逻辑请写在 `windows/start_windows.ps1` 中。

## 代码约定

- Python ≥ 3.11，类型标注完整；模块分层：`api → core / layout / gcode / grbl / machine → hwfont_sdk`，下层不得导入 `inkcraft.api.app`。
- 排版与预览统一使用 **纸面坐标**（mm，左上原点，y 向下），机器坐标只在 `inkcraft.machine.geometry` 中换算。
- 用户可见文案使用简体中文；代码注释与标识符使用英文。
- 不提交以下内容：第三方商业软件及其授权文件、个人手稿扫描件、训练产物、`data/`、`dist/`、`.env`。

## 提交信息与 Pull Request

- 每个提交聚焦一件事，提交信息用中文简述「做了什么、为什么」，例如 `修复：步进Z轴抬笔方向判断`。
- 建议使用 SSH/GPG 签名提交（`git commit -S`）。
- PR 描述包含：改动概要、测试方式、截图（UI 改动）、关联 Issue。
- 提交即表示你同意以 [Apache License 2.0](LICENSE) 授权你的贡献。

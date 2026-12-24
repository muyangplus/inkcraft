# 安装与启动

[English](en/getting_started.md) | 简体中文

本文说明如何从源码安装、启动、配置、更新和备份墨迹工坊。Windows 便携包的用法见
[Windows 安装与使用](../windows/README_WINDOWS.md)。

## 1. 环境要求

| 项目 | 要求 | 说明 |
| --- | --- | --- |
| Python | 3.11 或更高版本 | 推荐用 [uv](https://docs.astral.sh/uv/) 管理 |
| Node.js | 20 或更高版本 | 只在构建工作台页面时使用 |
| 显卡 | 可选 | 只有 [MinerU 解析](mineru.md)需要 NVIDIA GPU，建议显存 ≥ 8 GB |

解析 Word 文稿（含公式）使用内置解析器，不需要安装 pandoc 或 LibreOffice。

## 2. 安装

### 使用 uv

```bash
git clone https://github.com/muyangplus/inkcraft.git
cd inkcraft
uv sync --all-packages --extra ocr
npm --prefix frontend ci
npm --prefix frontend run build
```

后三条命令依次安装 Python 依赖、安装前端依赖和构建工作台页面。本文之后的命令都在仓库根目录 `inkcraft` 中执行。

`ocr` 可选组件用于拍照导入、构建字库时的识字检查和图片公式识别。不需要时，把 `uv sync --all-packages --extra ocr` 换成 `uv sync`。

### 使用 pip

不使用 uv 时，把上面的 `uv sync` 一条换成：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e packages/hwfont_sdk -e "backend[ocr]" -e "colab_builder[ocr]"
```

在 Windows 的 PowerShell 中，第二条改为 `.venv\Scripts\Activate.ps1`。用 pip 安装 `ocr` 组件需要 Python 3.11 或 3.12；不需要该组件时，去掉两处 `[ocr]`，Python 版本不受此限制。

用这种方式安装后，先激活 `.venv`，并去掉本项目文档中各命令开头的 `uv run`。

## 3. 启动

```bash
uv run python -m inkcraft
```

启动后在浏览器中打开 <http://127.0.0.1:8765>。首页返回 404 时，说明还没有构建工作台页面。

### 启动参数

| 参数 | 环境变量 | 说明 |
| --- | --- | --- |
| `--host` | `INKCRAFT_HOST` | 监听地址，默认 `127.0.0.1`。改为其他地址前，请先阅读[安全须知](../SECURITY.md#使用安全须知) |
| `--port` | `INKCRAFT_PORT` | 端口，默认 `8765` |
| `--auto-port` | — | 端口被占用时，自动改用后面的空闲端口 |
| `--open-browser` | — | 启动后自动打开浏览器 |
| `--fonts-dir` | `INKCRAFT_FONTS_DIR` | 笔迹字库目录，默认 `fonts/` |
| `--data-dir` | `INKCRAFT_DATA_DIR` | 运行数据目录，默认 `data/` |
| `--mock-speed` | `INKCRAFT_MOCK_SPEED` | 仿真机的速度倍率，默认 `10` |
| `--no-mcp` | `INKCRAFT_MCP=0` | 关闭供 AI 助手使用的 MCP 服务 |
| `--log-level` | — | 终端日志级别，默认 `info` |

以下设置只有环境变量：

| 环境变量 | 说明 |
| --- | --- |
| `INKCRAFT_UPDATE_CHECK=0` | 关闭后台检查更新，也可在「设置 → 更新与帮助」中关闭 |
| `INKCRAFT_ALLOWED_ORIGINS` | 额外允许访问接口的网页来源，用逗号分隔，见[安全须知](../SECURITY.md#使用安全须知) |
| `INKCRAFT_STROKE_DATA_URL` | 标准笔顺数据的下载地址，见[构建笔迹字库](font_building.md#标准笔顺数据) |
| `INKCRAFT_MINERU_PYTHON` | MinerU 环境中的 Python 路径，见 [MinerU 解析](mineru.md#2-配置) |
| `INKCRAFT_ROOT_DIR` | 程序根目录，默认自动判断，一般不需要设置 |

环境变量也可以写入仓库根目录的 `.env`，每行一条 `名称=值`。系统中已设置的同名变量优先，启动参数优先于环境变量。
用 `uvicorn` 直接启动后端时不读取 `.env`。

## 4. 第一次使用

全新安装后首次打开时，顶栏下方的首次使用引导会依次带你选择书写者、导入文稿、仿真试写和连接写字机，每完成一步自动打勾。
引导可以随时跳过，之后在「设置 → 更新与帮助」中重新打开。它不会自动连接或移动写字机。

不用引导时，可以这样在仿真机上走一遍：

1. 打开「设置 → 仿真与演示」，开启演示模式。它提供演示书写者、版式和样例文稿，并改用仿真机。
2. 选择书写者，再导入文件或直接输入文字，等待排版完成。
3. 在右侧「写字机」面板点击「连接」，设为 0 点。
4. 在底部控制条依次点击「外框试跑」和「开始书写」。

换用真实写字机时，先断开连接，再把串口从「仿真机」改为「自动识别串口」，然后按[首次连接](machine_control.md#1-首次连接)操作。

## 5. 更新

- **Windows 便携包**：默认自动更新，见 [Windows 安装与使用](../windows/README_WINDOWS.md#4-更新)。
- **源码安装**：程序只提示新版本，不自动安装。更新时先关闭程序，再执行：

  ```bash
  git pull
  uv sync --all-packages --extra ocr
  npm --prefix frontend ci
  npm --prefix frontend run build
  ```

  安装时没有选 `ocr` 组件或使用了 pip 的，第二条换成当时使用的安装命令。

## 6. 数据与备份

运行数据默认保存在 `data/`，包括文稿、排版结果、机台档案和作业记录，各目录的内容见[架构说明](architecture.md#8-运行数据)。
笔迹字库在 `fonts/`。

### 设置备份

设置备份用于换电脑或重装：

1. 在旧电脑上打开「设置 → 备份」，点击「导出备份」，得到 `inkcraft-settings-日期.json`。
2. 在新电脑上打开同一处，点击「从备份导入…」并选择该文件。
3. 核对将新增、覆盖和跳过的内容。同名但内容不同的项目，需逐个选择覆盖、保留两份或不导入。
4. 确认后写入。备份里没有的现有内容不会被删除。

| 包含 | 不包含 |
| --- | --- |
| 机台档案（含自定义起止代码与宏）和当前使用的机台 | 文稿、笔迹字库、签名与图形、底稿图片 |
| 版式预设、个人模板 | 作业记录、按名单填写的内容 |
| 外观与配色 | 串口号、更新设置、提醒设置、窗口与面板状态 |
| 自动清理旧排版的开关 | AI 写作的密钥与设置、`.env` 与 `config/` |

导入的机台参数会影响真机动作，书写前请核对参数并先做一次外框试跑。书写、暂停或写字机动作期间不能导入。

### 完整备份

文稿和笔迹字库不在设置备份里。需要完整备份时，先关闭程序，再复制 `data/` 与 `fonts/` 两个目录。
`data/` 中可能有 AI 写作的密钥，分享给他人前请先在「AI 写作设置」中清除。

## 7. 运行日志

运行日志保存在 `data/logs/inkcraft-日期.jsonl`，每天一个文件，每行一条 JSON，保留最近 14 个文件。

- **包含**：程序警告与错误堆栈、作业进展、报警与急停、机台状态变化和后台任务结果。
- **不包含**：逐行串口通信和网页访问记录。串口通信在工作台左下角的「日志」中查看。

日志可能带有文件名、文档标识和本机路径，反馈问题前请先检查。

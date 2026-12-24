# 墨迹工坊 InkCraft —— 多书写者笔迹排版与 GRBL 写字机上位机

<p align="left">
  <a href="https://github.com/muyangplus/inkcraft"><img alt="GitHub" src="https://img.shields.io/badge/GitHub-muyangplus%2Finkcraft-181717?logo=github&logoColor=white"></a>
  <a href="https://github.com/muyangplus/inkcraft/stargazers"><img alt="Stars" src="https://img.shields.io/github/stars/muyangplus/inkcraft?logo=github&style=flat"></a>
  <a href="https://github.com/muyangplus/inkcraft/issues"><img alt="Issues" src="https://img.shields.io/github/issues/muyangplus/inkcraft?logo=github"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/License-Apache--2.0-blue.svg"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="Node 20+" src="https://img.shields.io/badge/Node.js-20%2B-339933?logo=nodedotjs&logoColor=white">
  <img alt="React 18" src="https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white">
  <img alt="GRBL 1.1" src="https://img.shields.io/badge/GRBL-1.1-orange">
</p>

> 墨迹工坊是在本机运行的写字机上位机：用手写扫描件构建开放的 `.hwfont` 笔迹字库（本机或 Google Colab），把 DOCX / PDF / 文本（含数学公式、表格、数据图表）排版为手写风格的单线笔画，再通过 GRBL 1.1 写字机流式书写到纸上。术语与写作口径见 [docs/README.md](docs/README.md)。

---

## 核心特性

- **开放的单文件笔迹字库 `.hwfont`（SQLite v1 + `HWS1` 二进制笔画编码）**
  - 每位书写者对应一个可拷贝、只读、可热插拔的笔迹字库文件（`0..1000` 整数坐标系，保存笔顺与起收笔方向）。
  - 支持**同字异形**（每字 3–4 个以上异形，最近 N 次不重复抽样）、**拟人化扰动**（逐字缩放、倾角、基线波动、字符微偏移）与**多字体混写**（多位书写者按权重逐字混排）。
  - 仓库 `fonts/` 预置 3 套演示笔迹字库（林清河行楷、陈墨白行书、苏工图工程体）。
- **文档解析与两种排版模式**
  - 可把照片和扫描件中的文字识别成文稿（在本机识别，需要 `ocr` 可选依赖），核对后再排版；修改文稿可撤销，并可恢复到之前的版本。
  - 支持导入 `.docx`、`.pdf`、`.txt` / `.md`（自动识别 UTF-8 / UTF-16 / GBK），包括正文、LaTeX 数学公式、表格与柱 / 折 / 饼 / 散点数据图表。
  - **智能重排（Reflow）**：重新排版书写，支持中文禁则、横线 / 方格对齐、孤寡行控制、自动分页。
  - **竖排与信笺**：可切换为从上到下、从右到左的竖排，标点按竖排位置书写；内置竖排信笺（界栏）与横排信笺（横线）预设，格线默认只在预览中显示，也可由写字机画出。
  - **重点标记与拼音**：保留 Word 与 Markdown 中的下划线、着重号和加粗（加粗以重复描写表现）；横排时可在汉字上方加拼音，可配四线格，多音字可手动更改。
  - **原稿套打（Overlay）**：叠加原 PDF 的半透明底图，按原位置书写（面向 PDF，DOCX 请先另存为 PDF）；支持整页平移 / 旋转 / 缩放校准与块级 `nudge_mm` 微调，适合打印好的表格或作业纸。
  - **公式与图表单线化**：内置 LaTeX 子集单线盒模型（分式、根号、积分、矩阵、上下标），图表转为手绘单线并以不同剖面线（Hatching）填充。
- **浏览器工作台与写字机安全控制**
  - 分页矢量预览（`Float32Array` 零拷贝路径流）、空移路径显示、书写顺序预演、**外框试跑（Frame Check）**。
  - 排版效果可导出为矢量 **PDF / SVG**（按纸张实际尺寸，可选包含底稿），也可导出 G-code。
  - 按纸面方向点动（`$J=`）、工作坐标置零（`G92 X0 Y0`）、**暂停 → 换笔 → 原位续写**、多页换纸提示、双面书写（先正面后背面）、换纸 / 写完 / 报警的声音与桌面通知、**带抬笔的急停（E-Stop）**、断点续写。
  - **只写选中的部分**：在画布上框选几行或一块，只补写这些笔画；**书写队列**：几份文稿依次书写，每份之间停下等人换纸。
  - **书写历史**：记录每次书写的时间、用时与完成情况，可一键载入当时的内容和设置重写；对零点和开始书写仍由人操作。
  - **识别表格空位**：选择空白表格（PDF 或图片），自动找出空单元格、方框和横线，确认后生成书写区域；身份证号、作文格可一格一字。目前只用自制表格和模拟扫描件测试过。
  - **按名单批量填写**：用 Excel（.xlsx）或 CSV 名单填写书写区域，每行一份；书写前列出超框与缺字，逐张换纸，中断后从那一份继续。
  - 默认按最短书写时间排列笔画，书写时不遵循笔顺；需要保留文字笔顺时，在「精调」的「书写路径与速度」中选择「保留文字笔顺」。
  - **多色笔**：标题、正文、公式、表格线等可用不同颜色的笔，每页按笔分批书写，写完一支停下提示换笔。换笔后的位置精度尚未在真实写字机上验证。
  - 内置 **MockGrbl 仿真器**：无需写字机即可完整联调与自动化测试，在「写字机」面板的串口列表中选「仿真机」即可。
  - **签名与图形**：手绘签名或导入 SVG 线稿，存为素材，反复放到不同文稿上。
- **写字机控制方案（兼容奎享雕刻式 GRBL 写字机）**，详见 [docs/machine_control.md](docs/machine_control.md)
  - 舵机 / 步进 Z / 激光三种笔控；落笔后与抬笔前暂停、开始时自动置零、完成后休眠、单步发送、自定义起止代码与宏。
  - 通用坐标换算（四角原点、机器轴向、XY 互换、偏移、旋转），支持「左上原点、向下书写为 -Y」的写字机。
  - **校准**：画标准线段校正尺寸，画试写网格挑选落笔轻重和书写速度，测出各支笔的笔尖偏移并自动补偿。
  - **笔锋**：步进 Z 机型可在起笔、收笔和转折时改变落笔深度，用软头笔写出粗细变化；默认关闭，尚未在真实写字机上验证。
  - **套打对位**：用纸上的两个点找准印好的表格，纸张放歪也能填进格子。
  - 串口自动识别（优先 CH340），不依赖固定 COM 号；连接时读取固件参数（`$$`）并可在界面修改，`$13=1` 英寸上报自动换算；兼容 GRBL 0.9。
- **检查更新与自动更新**：显示新版本的更新内容；Windows 便携包可自动下载并在下次启动时安装，GitHub 连接不畅时自动改用镜像源
- **设置备份与恢复**：把机台档案、版式预设、个人模板、外观与配色、自动清理旧排版的开关导出为一个文件，换电脑后预览确认再导入
- **接入 AI 助手（MCP）**：Claude、Cursor 等 AI 助手可以建文稿、排版、预览并送到工作台，由你核对后开始书写，详见 [docs/mcp.md](docs/mcp.md)
- **手机查看**：同一局域网内的手机扫码配对后，可查看书写进度、暂停和急停，不能启动书写；默认关闭，详见 [docs/phone.md](docs/phone.md)
- **AI 写作**：接入你自己的模型服务（OpenAI 兼容或 Anthropic 接口），在工作台里起草、改写和校对文稿；默认关闭，详见 [docs/ai_writing.md](docs/ai_writing.md)
- **笔迹字库构建器（本机或 Google Colab）**
  - 从书写者的 A4 手写扫描件完成矫正、格线滤除、笔顺恢复、笔迹训练、多异形生成与质检，导出 `.hwfont`。本机构建只需 CPU，扫描件不离开本机，完成后自动加入书写者列表。
  - **手写板录字**：用手写板、触屏笔或鼠标逐字书写，直接生成字库，不用打印和扫描，并记录真实笔顺。

---

## 系统架构

```mermaid
flowchart LR
    subgraph Builder["笔迹字库构建（本机或 Google Colab）"]
        C1["生成 A4 采集表<br/>ArUco + 青/红网格"] --> C2["扫描件矫正<br/>去格线、切字"]
        C2 --> C3["笔顺恢复<br/>笔迹训练与异形生成"] --> C4["质检与识字检查<br/>导出 .hwfont"]
    end

    subgraph Local["上位机（本机，可选 NVIDIA GPU）"]
        UI["React + Canvas 2D<br/>浏览器工作台"] <--> API["FastAPI + WebSocket<br/>本地后端服务"]
        API --> PARSE["DOCX / PDF 解析<br/>MinerU Pipeline 子进程"]
        API --> COMP["单线排版引擎<br/>重排 / 套打 / 公式 / 图表"]
        API --> GRBL["GRBL 1.1 控制与流控<br/>128B 字符计数 / MockGrbl"]
        AI["AI 助手（MCP）"] --> API
    end

    C4 -- ".hwfont 笔迹字库热插拔" --> API
    GRBL <--> ARM["USB 串口<br/>GRBL 写字机（舵机 / 步进 Z / 激光）"]
```

### 目录结构

```text
inkcraft/
├── packages/hwfont_sdk/     # 后端与 Colab 共享的 .hwfont 编解码与校验 SDK
├── backend/inkcraft/        # FastAPI 后端：api / core / docparse / layout / writers / gcode / grbl / machine / mcp_server / ai_writing / phone
├── frontend/                # React 18 + TypeScript + Vite + Zustand + Canvas 2D 工作台
├── colab_builder/           # 笔迹字库构建器：采集表、扫描切字、笔顺恢复、笔迹训练、质检导出
│   ├── hwbuilder/           # 构建流程与命令行（python -m hwbuilder）
│   └── notebooks/           # 3 份 Google Colab Notebook
├── config/                  # 内置机台档案 (default_profiles.json) 与 MinerU 配置模板
├── fonts/                   # 内置演示笔迹字库
├── scripts/                 # OpenAPI 导出、演示笔迹字库生成、MinerU 显存压测、Windows 打包
├── windows/                 # Windows 一键安装 / 启动脚本
├── docs/                    # 文档索引与术语 (README.md)、架构、功能梳理、写字机控制、AI 接入、AI 写作
└── tests/                   # 单元测试、确定性回归与 MockGrbl 集成测试
```

> `source/`（第三方软件、授权文件、手写扫描件等本地素材）、`data/`、`dist/`、`.env` 以及个人笔迹字库不纳入版本库。

---

## 本地安装

### 环境要求

- **Python**: `>= 3.11`（推荐使用 [`uv`](https://docs.astral.sh/uv/) 管理 workspace）
- **Node.js**: `>= 20`（用于构建浏览器工作台前端）
- **可选**：**NVIDIA GPU（建议显存 ≥ 8 GB）+ CUDA 12.x**，用于本地 MinerU `pipeline` PDF 解析（未安装 MinerU 时自动使用 PyMuPDF 结构化解析器）

DOCX（含 OMML 公式）由内置解析器处理，不需要安装 pandoc 或 LibreOffice。

### 1. 安装 Python Workspace（`uv`）

在仓库根目录执行，会同步全部成员包（`hwfont_sdk`、`backend`、`colab_builder`）与测试依赖：

```bash
uv sync
```

如需拍照导入文稿、构建字库时的识字检查，或识别 PDF 图片中的公式，再安装 `ocr` 可选依赖：

```bash
uv sync --all-packages --extra ocr
```

不使用 `uv` 时，改用 venv 可编辑安装：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e packages/hwfont_sdk -e backend -e colab_builder
```

### 2. 安装并构建前端工作台（`npm`）

```bash
cd frontend
npm install
npm run build
cd ..
```

### 3. （可选）重新生成 3 套内置演示笔迹字库

仓库 `fonts/` 已自带 3 套演示笔迹字库；如需重新生成：

```bash
uv run python scripts/generate_demo_writers.py
```

---

## 一键启动

### 生产 / 本地桌面模式（推荐）

构建好 `frontend/dist` 后，直接执行：

```bash
uv run python -m inkcraft
# 或在激活 .venv 后执行：
python -m inkcraft
```

默认监听 `http://127.0.0.1:8765`，同时提供前端工作台与后端接口。若访问首页返回 404，说明尚未构建前端，请先执行上一节第 2 步。

常用启动参数（完整列表见 `python -m inkcraft --help`）：

| 参数 | 环境变量 | 说明 |
| --- | --- | --- |
| `--port` | `INKCRAFT_PORT` | 端口，默认 `8765` |
| `--auto-port` | — | 端口被占用时自动顺延 |
| `--open-browser` | — | 启动后自动打开浏览器 |
| `--mock-speed` | `INKCRAFT_MOCK_SPEED` | GRBL 仿真的速度倍率，默认 `10` |
| `--fonts-dir` | `INKCRAFT_FONTS_DIR` | 笔迹字库目录，默认 `fonts/` |
| `--no-mcp` | `INKCRAFT_MCP=0` | 关闭供 AI 助手使用的 MCP 服务 |
| — | `INKCRAFT_UPDATE_CHECK=0` | 关闭后台检查更新（也可在「设置」中关闭） |
| `--data-dir` | `INKCRAFT_DATA_DIR` | 运行数据目录（文档、排版、机台档案、日志），默认 `data/` |

环境变量也可写入仓库根目录的 `.env`；系统中已设置的同名变量优先。

运行日志保存在 `data/logs/inkcraft-日期.jsonl`，每天一个文件，每行一条 JSON，保留最近 14 个文件。内容包括程序警告与
错误堆栈、作业进展、报警与急停、机台状态变化和后台任务结果；不含逐行串口通信（在工作台左下角「日志」中查看）和网页访问记录。
日志可能带有文件名、文档标识和本机路径，反馈问题前请先检查。

### 第一次使用（不需要写字机）

全新安装后首次打开时，顶栏下方的 **首次使用引导** 会依次带你选书写者、导入文稿、仿真试写和连接写字机，做完一步自动打勾。
可以随时跳过，之后在 **设置 → 帮助与反馈** 中重新打开。引导不会自动连接或移动写字机。

不用引导时，按以下步骤操作：

1. 点击左下角 **设置**，打开「仿真与演示」中的 **演示模式**，解锁内置演示书写者、版式与样例文档，并改用仿真机。
2. 选择书写者，导入 `.docx` / `.pdf` / `.txt` / `.md` 文件或直接输入文本，等待排版预览。
3. 在右侧「写字机」面板点击 **连接**，再用底部控制条依次执行 **外框试跑** 与 **开始书写**，观察完整流程。
4. 使用真实写字机前，先断开连接，再把「写字机」面板的串口从 **仿真机** 改回 **自动识别串口**，然后按[写字机接线与安全操作](#写字机接线与安全操作)执行。

### 换电脑或重装：备份设置

1. 在旧电脑上打开 **设置 → 备份**，点击 **导出备份**，得到一个 `inkcraft-settings-日期.json` 文件。
2. 在新电脑上打开同一处，点击 **从备份导入…** 并选择该文件。页面先列出将新增、覆盖和跳过的内容，确认后才写入。
3. 同名但内容不同的项目需逐个选择 **覆盖**、**保留两份** 或 **不导入**。备份里没有的现有内容不会被删除。

| 备份包含 | 备份不含 |
| --- | --- |
| 机台档案（含自定义起止代码与宏）、当前使用的机台、版式预设、个人模板、外观与配色、自动清理旧排版的开关 | 文稿、笔迹字库、作业记录、底稿图片、串口号、撤销尺寸校准用的旧步数、更新设置、AI 写作的密钥与设置、按名单填写的内容、提醒设置、窗口与面板状态、`.env` 与 `config/` |

导入的机台参数会影响真机动作，书写前请核对参数并先做一次外框试跑。书写、暂停或写字机动作期间不能导入。
文稿和笔迹字库不在备份里，请另行保存：关闭程序后复制 `data/` 与 `fonts/` 目录。

### 常用快捷键

| 按键 | 作用 |
| --- | --- |
| `Esc` | 写字机运动中：**急停**；其他情况：关闭弹窗或取消当前工具 |
| `Shift+Space` | 暂停 / 续写 |
| `Alt+1` / `Alt+2` / `Alt+3` | 切换到画布 / 分屏 / 文稿 |
| `Alt+4` | 打开或关闭书写历史 |
| `Alt+5` | 打开或关闭书写队列 |
| `Alt+A` | 打开或关闭 AI 写作 |
| `?` | 打开或关闭快捷键说明 |
| `0` / `1`、`+` / `-` | 适应窗口 / 100% 比例、放大 / 缩小 |
| `[` / `]` | 上一页 / 下一页 |
| `Alt+[` / `Alt+]` | 跳到上一个 / 下一个缺字 |
| `M` | 框选几行或一块，只写这部分；加选按住 `Shift`，减选按住 `Alt` |
| `R` / `V` | 框选书写区域 / 拖拽画布 |
| `T` / `B` / `U` | 显示或隐藏空移 / 外框 / 底稿 |
| `K` | 播放或暂停书写顺序预演 |

开启「键盘控制」后，`W` `A` `S` `D` 与方向键点动写字机，`P` 切换抬落笔；套打时选中一块内容，可用方向键微调位置。

分屏或文稿视图中，光标不在输入框里时，`Ctrl+Z` / `Ctrl+Shift+Z` 撤销 / 重做对文稿的修改。

微调字形时，方向键移动选中的点、笔画或整字（加 `Shift` 每次 10 格），`Delete` 删除选中的点或笔画，`Ctrl+Z` / `Ctrl+Shift+Z` 撤销 / 重做。

手写板录字时，`Enter` 或空格写下一个字，`←` / `→` 切换字，`Backspace` 或 `Ctrl+Z` 撤销一笔。

快捷键只在工作台页面处于焦点时有效；真机书写时请同时准备好物理断电手段。

### 开发联调模式（前后端热重载）

```bash
# 终端 1：启动 FastAPI 后端
uv run uvicorn inkcraft.api.app:create_app --factory --reload --host 127.0.0.1 --port 8765

# 终端 2：启动 Vite 前端（默认代理 /api 与 /ws 到 8765）
cd frontend && npm run dev
```

---

## MinerU `pipeline` GPU 解析部署（可选）

为了让排版、浏览器 Canvas 2D 与 PDF 解析共用一块显卡，墨迹工坊**只使用 MinerU `pipeline` 后端**，不使用 `vlm-vllm-engine` / `vlm-sglang-*` 等按比例预占显存的 VLM 后端。下文以 12 GB 显存为例。

### 1. 创建独立 MinerU 虚拟环境（隔离 PyTorch/CUDA 依赖）

```bash
uv venv runtime/mineru-venv --python 3.11
uv pip install --python runtime/mineru-venv/bin/python "mineru[pipeline]"

# 预先下载离线模型权重到本地缓存
runtime/mineru-venv/bin/mineru-models-download
```

### 2. 配置 `config/mineru.env`

复制模板文件并根据本机路径调整：

```bash
cp config/mineru.env.example config/mineru.env
```

关键配置说明（见 [config/mineru.env.example](config/mineru.env.example)）：

```ini
# cuda 或 cpu；设为 cpu 时不再尝试 GPU
MINERU_DEVICE_MODE=cuda
# 单块显存预算（GB）；以 12 GB 显存为例设为 8，显存较小时请调低，最小 2
MINERU_VIRTUAL_VRAM_SIZE=8
# 每块页数，各块串行解析，最小 1
MINERU_CHUNK_PAGES=10
# 纯离线运行，使用已下载的模型
MINERU_MODEL_SOURCE=local
# MinerU 虚拟环境中的 Python；装在 runtime/mineru-venv 时可留空，会自动查找
INKCRAFT_MINERU_PYTHON=/path/to/inkcraft/runtime/mineru-venv/bin/python
```

该文件由 `python -m inkcraft` 在启动时读取，修改后需重启，优先级低于系统环境变量和 `.env`；用 `uvicorn` 直接启动后端时两个文件都不会读取，请改用系统环境变量。

某一块解析失败时，自动拆半并降低显存预算重试，仍失败则改用 CPU。

### 3. 显存峰值压测（以 12 GB 显存为例）

使用内置监控脚本（200ms 间隔轮询 `nvidia-smi`）验证多页混排 PDF 的峰值显存 **≤ 8.5 GB**：

```bash
uv run python scripts/bench_mineru_vram.py \
  --pdf /path/to/sample_50p.pdf \
  --chunk-pages 10 \
  --max-vram-gb 8.5 \
  --json-report /tmp/mineru_vram_report.json
```

---

## 写字机接线与安全操作

支持标准 **GRBL 1.1** USB 串口固件（兼容 GRBL 0.9，波特率默认 `115200`）。写字机的全部参数保存在**机台档案**中，内置机台档案见 [config/default_profiles.json](config/default_profiles.json)，参数说明见 [docs/machine_control.md](docs/machine_control.md)。串口默认「自动识别」，连接时自动读取固件参数（`$$`）并校验关键项。

首次使用真实写字机前，请先阅读[写字机连接与控制](docs/machine_control.md)，并确认以下几点：

- **选对机台档案**：奎享兼容写字机用 `kx_grbl_stepper_z`（步进 Z）或 `kx_grbl_laser`（激光）；坐标恒为正的机器用 `corexy_servo_a4`（舵机）或 `gantry_z_a3`（步进 Z）。
- **舵机抬笔方向**：`M5`（PWM=0）必须是抬笔，`M3 S90` 是落笔，这样上电、报警或急停时笔尖会自动抬起。舵机笔控还须设置 `$32=0`。
- **书写顺序**：连接 → 点动到纸张左上角并点击 **设为 0 点** → **外框试跑** → **开始书写**。
- **急停**：点击急停按钮，或在运动中按 `Esc`。排查后须 **解锁** 并重新置零，才能再次书写。
- **未写完的作业**：显示在「写字机」面板的「上次作业未写完」卡片中，纸张没有移动时可从断点续写。

---

## 构建笔迹字库：本机与 Google Colab

只有书写者纸面扫描件、没有书写过程轨迹时，可用笔迹字库构建器从扫描件恢复笔顺并生成 `.hwfont`。构建可在本机完成，也可在 Google Colab 完成；在浏览器工作台「笔迹 → **`+ 构建新笔迹`**」中切换，或使用命令行 `python -m hwbuilder`。

### 方式 A：本机构建（工作台与命令行，扫描件不离开本机）

只用 CPU 就能完成，不需要 PyTorch、显卡或云端，Windows 与 Linux 相同。

- **标准笔顺数据（建议先下载）**：程序自带的汉字笔顺只有 62 个。没有这份数据时，没写过的汉字大多不会出现在字库里。在工作台点击 **下载笔顺数据**，或运行 `python -m hwbuilder stroke-data`，会从 MakeMeAHanzi 项目下载约 30 MB 的 `graphics.txt`，核对校验值后存到 `data/font_builder/priors/`。该数据按 Arphic Public License 授权，不随本仓库分发。
- **训练**：把每个手写字与标准笔顺配准，学习笔画位置和形状上的习惯，再套用到没写过的字。至少需要 20 个手写汉字，建议用 `standard` 采集表。构建结果会给出在没参与训练的字上误差减少了多少。
- **本机 GPU（`local_gpu`，实验性）**：已安装 PyTorch CUDA 时，会额外尝试 SDT-LoRA 神经网络微调。目前没有预训练权重，几百个样本通常不够；只有在没参与训练的字上优于标准笔顺时才会采用，否则自动改用上面的笔迹模型。

无法访问 GitHub 时，可在别处下载 `graphics.txt`，再用 `python -m hwbuilder stroke-data --from-file graphics.txt` 导入；也可用环境变量 `INKCRAFT_STROKE_DATA_URL` 指定镜像地址，下载后同样会核对校验值。

**识字检查**：安装 `ocr` 可选依赖后（Windows 安装脚本已包含），导出前会用离线中文识别模型检查 GB2312 一级常用字，认不出的字形不入库并重新生成；仍不合格的字会列在构建结果里，建议重写。字迹较草、误拦较多时，可在工作台取消勾选，或在命令行加 `--ocr-check off`。

**工作台操作**：
1. 点击 **`+ 构建新笔迹`**，选择**本机训练**，首次使用时先点击 **下载笔顺数据**；
2. **第 1 步**：选择采集模板（`quick` 1 页 / `standard` 多页 / `custom` 自定义字表），生成并下载 A4 PDF 采集表；
3. **第 2 步**：上传手写扫描件（或勾选「合成样例扫描件」试跑全流程），填写书写者名称、字库范围与每字异形数后开始训练（常用汉字 3755 字约需 5 分钟）；
4. **第 3 步**：查看 `segment → align → synthesize → qc → export` 进度，完成后笔迹字库自动加入书写者列表并设为当前书写者。

**手写板录字**：有手写板、手写屏或触屏电脑时，可以不打印、不扫描：

1. 在「笔迹」面板点击 **手写板录字**，选择新建字库和要写的字；给已有字库补字时点击 **手写板补字**；
2. 在画板上逐字书写，按回车写下一个。每个字自动保存，可随时关闭，下次从「接着写」继续；
3. 点击 **生成字库**。可以先写几十个字就生成，以后接着写，再加进去。

录下的笔顺只在「精调 → 书写路径与速度」选择「保留文字笔顺」时用于书写。在另一台平板上写时，须用 `--host 0.0.0.0` 启动，让同一局域网内的设备能打开页面；接口没有登录验证，只应在可信的网络中这样做。

**缺字补写**：文稿里有字库没有的字时，不必重新构建：

1. 点击画布上方缺字导航条的 **补写**，或「笔迹」面板的 **补写**，核对要补的字后生成采集表并打印；
2. 手写后扫描，在同一窗口从「最近的补写表」选中这张表（编号印在纸的上方），上传扫描件并点击 **并入字库**。多页时按印好的页码条自动填页码，文件顺序不限；没认出的需手动选，填好的也可以改；
3. 核对加入的字形。没写或没通过的字可再生成一张表；不满意时可恢复到补写前。

原有的字不会改变。演示字库也不会被修改，补写的字会存到它的副本。

**自动补字**：不想手写时，点击缺字导航条或「笔迹」面板的 **自动补字**，从字库已有的字学习笔迹并生成缺少的汉字：

1. 选择当前文稿的缺字、缺少的常用字，或自己输入，点击 **生成预览**；
2. 与字库原有的字对比，点一下去掉不满意的字，再点击 **加入字库**。

至少需要 20 个可用的汉字才能学习笔迹。生成的字在「笔迹 → 字形」中标为「自动生成」，以后手写补写同一个字会替换它。标点、字母和数字不能自动生成。

**微调字形**：在「笔迹 → 字形」中点开一个字，对要改的异形点击 **微调**。「移动」用来移动、缩放、旋转一笔或整字，「调点」用来拖动和增删点，「加笔」用来画新的一笔；
右侧可调整笔顺、换起笔方向，并查看实际书写效果。保存只改这一个异形，可随时恢复到第一次修改前。

**字帖生成**：点击「笔迹」面板的 **字帖**，用当前书写者的字作范字，生成田字格、米字格或方格的 A4 PDF。文字默认取自当前文稿，可改；版式有「逐字练习」和「通篇临摹」。
范字也可由写字机写：连方格边线一起写，或先勾选「只印格子」打印（打印时选「实际大小」），再放上写字机。

**命令行（`python -m hwbuilder`）**：

```bash
# 1) 检测本机 GPU / PyTorch / OpenCV 能力
uv run python -m hwbuilder capabilities

# 2) 下载标准笔顺数据（只需一次）
uv run python -m hwbuilder stroke-data

# 3) 生成可打印 A4 ArUco 采集表与 manifest.json
uv run python -m hwbuilder sheets --preset quick --writer zhangsan --grid-color cyan --out ./work/sheets

# 4) 从扫描件（或 --demo-synthetic 样例）在本机构建并校验 .hwfont
uv run python -m hwbuilder build \
  --writer-name "张三" \
  --writer-alias "行楷·本机自建" \
  --scans ./work/scans/page_000.png \
  --manifest ./work/sheets/manifest.json \
  --engine auto \
  --variants 4 \
  --out ./fonts/zhangsan_v1.0.hwfont
```

### 方式 B：Google Colab 构建

不方便在本机运行时使用。

- **打包任务**：在 **`+ 构建新笔迹`** 中切换到 **Google Colab 构建**，上传扫描件后点击「打包下载 Colab 任务包（.zip）」（接口 `POST /api/v1/font-builder/colab-bundle`），得到包含 3 份 Notebook、`hwbuilder` 与 `hwfont_sdk` 源码、配置文件、`manifest.json` 和扫描件的 `inkcraft_colab_bundle.zip`。扫描件会随任务包上传到你自己的 Google Drive。
- **运行 Notebook**：解压到 Google Drive 后在 Colab 依次运行：
  1. **[`01_generate_sheets.ipynb`](colab_builder/notebooks/01_generate_sheets.ipynb)** — 生成带 4 角 `DICT_4X4_50` ArUco 定位码与淡青/淡红色可滤除格线的 A4 PDF 与 `manifest.json`（彩色 100% 打印，0.5–0.7 mm 黑色中性笔书写，300–600 DPI 彩色扫描）。
  2. **[`02_scan_to_trajectories.ipynb`](colab_builder/notebooks/02_scan_to_trajectories.ipynb)** — 按印好的页码条识别扫描页（文件顺序不限）、透视矫正、光照归一化、去网格切片、导出交互式 **`review.html`** 人工复核（可导出 `kept_ids.json`），再执行 Zhang-Suen 细化 + 标准笔顺先验（MakeMeAHanzi / Hershey）**TPS 非刚性配准**。
  3. **[`03_train_and_export.ipynb`](colab_builder/notebooks/03_train_and_export.ipynb)** — 学习书写风格参数并生成同字异形，自动质检（`0..1000` 边界、RDP 点密度、Chamfer 异形差异 `≥ 18u`、识字检查），导出并校验 `.hwfont`。样本足够时还会尝试 SDT-LoRA 微调（实验性），只有在没参与训练的字上优于标准笔顺时才用于生成字形。
- 下载生成的 `.hwfont`，在工作台「笔迹」中导入，或复制到 `fonts/`，即可直接使用。导入同一书写者的新版字库会替换 `fonts/` 中的旧文件，需要保留旧版时请先备份。

---

## 测试与常用维护命令

```bash
# 运行全部后端与 SDK 单元/集成测试
uv run pytest

# 导出 FastAPI OpenAPI 3.1 Schema 到 docs/openapi.json（供前端类型同步）
uv run python scripts/export_openapi.py

# 校验 OpenAPI 是否与代码保持同步（CI 会执行同样的检查）
uv run python scripts/export_openapi.py --check

# 由 docs/openapi.json 重新生成前端接口类型（src/api/schema.d.ts）
cd frontend && npm run gen:api && cd ..

# 前端单元测试
cd frontend && npm test && cd ..

# 前端 TypeScript 类型检查与生产构建
cd frontend && npm run typecheck && npm run build
```

用 `pip` 安装时，先执行 `pip install pytest pytest-asyncio httpx`，再去掉以上命令中的 `uv run`。测试使用 MockGrbl 仿真与合成样例，不需要写字机、GPU 或已构建的前端；依赖本地样例 PDF 的 5 项用例会自动跳过；未安装 `ocr` 可选依赖时，另有 3 项跳过。

---

## 相关文档

- 文档索引、术语表与写作口径：[docs/README.md](docs/README.md)
- 架构说明：[docs/architecture.md](docs/architecture.md)
- 功能梳理：[docs/FEATURES.md](docs/FEATURES.md)
- 写字机连接与控制（含奎享雕刻兼容）：[docs/machine_control.md](docs/machine_control.md)
- 接入 AI 助手：[docs/mcp.md](docs/mcp.md)
- AI 写作：[docs/ai_writing.md](docs/ai_writing.md)
- 手机查看：[docs/phone.md](docs/phone.md)
- Windows 安装：[windows/README_WINDOWS.md](windows/README_WINDOWS.md)
- 更新日志：[CHANGELOG.md](CHANGELOG.md)

---

## 参与贡献（Contributing）

欢迎提交 Issue 与 Pull Request。开发环境搭建、提交前检查（`pytest`、OpenAPI 同步、前端类型检查）、
代码约定与提交规范见 [CONTRIBUTING.md](CONTRIBUTING.md)。

1. Fork 本仓库并新建分支：`git checkout -b feat/your-feature`
2. 提交改动并确保测试通过：`uv run pytest`
3. 推送分支并发起 Pull Request，描述改动内容与测试方式

## 安全（Security）

发现安全漏洞请**不要**公开提交 Issue，请通过
[GitHub 私密漏洞报告](https://github.com/muyangplus/inkcraft/security/advisories/new) 联系维护者，
详见 [SECURITY.md](SECURITY.md)。服务默认只监听 `127.0.0.1`，请勿暴露到公网。

## 许可证（License）

本项目基于 [Apache License 2.0](LICENSE) 开源，版权声明见 [NOTICE](NOTICE)。

“奎享雕刻”为其权利人的商标；本项目独立实现兼容的 GRBL 控制方案，不包含、不分发、也不依赖其软件、组件或字体。

## 作者

**muyangplus** · [GitHub @muyangplus](https://github.com/muyangplus)

Copyright © 2026 muyangplus

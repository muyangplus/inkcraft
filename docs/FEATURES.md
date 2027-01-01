# 功能梳理

[English](en/FEATURES.md) | 简体中文

本文供维护者查找代码位置与接口。功能的用法见[使用指南](user_guide.md)，数据格式、处理流程与设计约定见[架构说明](architecture.md)，
接口字段以 [openapi.json](openapi.json) 为准，术语见[术语表](README.md#术语表)。

## 1. 模块清单

| 模块 | 目录 | 主要功能 |
| --- | --- | --- |
| 笔迹字库 SDK | `packages/hwfont_sdk` | `.hwfont`（SQLite + HWS1 笔画编码）读写与校验，同字多异形 |
| 后端入口 | `backend/inkcraft/__main__.py` | `python -m inkcraft`，读取 `.env` 与 `config/mineru.env`；可选自动选端口（`--auto-port`）与打开浏览器（`--open-browser`） |
| 配置 | `backend/inkcraft/config.py` | 目录与环境变量（`INKCRAFT_*`，兼容旧 `HANDWRITE_*`） |
| API | `backend/inkcraft/api` | FastAPI REST（`/api/v1`）+ WebSocket 遥测，Contract v1 Pydantic 模型 |
| 持久化 | `backend/inkcraft/core` | SQLite（文档、排版、作业、断点、机台档案）、文稿历史版本、书写队列、签名与图形素材、事件总线、后台任务、版式预设文件库、设置备份、旧排版清理、运行日志 |
| 文档解析 | `backend/inkcraft/docparse` | DOCX（含 OMML 公式、表格、图表）、PDF（MinerU / PyMuPDF）、TXT/MD（UTF-8/GBK 自动识别）、公式 OCR、照片文字识别、表格空位识别、名单读取 |
| 排版 | `backend/inkcraft/layout` | 重排（横排 / 竖排）、套打、信笺格线、下划线 / 着重号 / 加粗、拼音标注、书写区域、分页规则、LaTeX 单线公式、表格与图表手绘、拟人化扰动、按内容分配多色笔、按名单批量填写、字帖；签名与 SVG 线稿（`svg_import.py`，接口 `/drawings`）；排版结果导出为 PDF / SVG，多色笔按各自颜色导出，预览用的格线辅助线不导出（`vector_export.py`，接口 `GET /layouts/{id}/export`） |
| 书写者 | `backend/inkcraft/writers` | 笔迹字库热插拔注册表、异形选择器、多字体混写、Hershey 单线兜底、缺字补写与自动补字的写入和恢复、手写板录字的进度（接口 `/handwriting`） |
| G-code | `backend/inkcraft/gcode` | RDP 简化、最短书写时间路径优化（可选保留笔顺）、多色笔按笔分批、舵机/步进 Z/激光笔控、按笔补偿笔尖偏移、步进 Z 笔锋（`brush.py`）、落笔后与抬笔前暂停、自定义起止代码、外框试跑 |
| 机器适配 | `backend/inkcraft/machine` | 纸面↔机器坐标换算（含旋转）、串口自动识别、固件参数（`$$`）读写与校验；兼容奎享雕刻式控制方案（见[写字机连接与控制](machine_control.md)） |
| GRBL 控制 | `backend/inkcraft/grbl` | 128B 字符计数流控、状态解析（含英寸上报换算）、暂停/换笔/续写、多色笔自动停机换笔、急停、中断后断点续写、MockGrbl 仿真 |
| 更新 | `backend/inkcraft/update` | 检查 GitHub 上的新版本，从官网、GitHub 或镜像中选最快的线路下载，并按 GitHub 公布的校验值核对；由启动脚本在服务启动前安装（`python -m inkcraft.update`），失败时还原 |
| AI 接入 | `backend/inkcraft/mcp_server` | MCP 工具（`/mcp` 与 stdio 转接），通过 REST 接口排版并送到工作台；不能启动书写（见[接入 AI 助手](mcp.md)） |
| AI 写作 | `backend/inkcraft/ai_writing` | 用使用者自己的模型服务起草和修改文稿，支持 OpenAI 兼容与 Anthropic 接口；默认关闭（见 [AI 写作](ai_writing.md)） |
| 手机查看 | `backend/inkcraft/phone` | 单独端口上的手机页面：扫码配对、查看进度、暂停、急停；默认关闭，不能启动书写（见[手机查看](phone.md)） |
| 前端 | `frontend/src` | React + Zustand + Canvas 2D 工作台：文稿、纸张、笔迹为主线，填表、精调可选；画布预览与预演，写字机面板与书写控制条 |
| 笔迹字库构建 | `colab_builder/hwbuilder` | 采集表生成、扫描切字、笔顺恢复、本机笔迹训练、手写板录字、缺字补写、自动补字、质检与识字检查、导出 |
| Windows 打包 | `windows/`、`*.bat`、`scripts/package_windows_bundle.py` | 一键安装/启动、MinerU GPU 环境、便携包 |

## 2. 机器相关接口（`/api/v1/machine`）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/ports` | 列出串口，标注适配器类型与推荐端口（`recommended`） |
| GET | `/status` | 当前状态快照（与 WebSocket 的 `machine.status` 相同） |
| GET / PUT | `/profiles`、`/profiles/{id}` | 机台档案 |
| POST | `/connect`、`/disconnect` | `port` 为 `auto` 时自动识别 CH340/CP210x/FTDI 等；连接后读取 `$$` |
| GET / PUT | `/grbl-settings` | 读取固件 `$$`（含版本、英寸上报、告警）/ 写入 `$N=值` |
| GET | `/calibration` | 校准信息：线段长度范围、固件步数、试写档位、已画的图案 |
| POST | `/calibration/size/draw`、`/calibration/size/preview`、`/calibration/size/apply`、`/calibration/size/restore` | 画标准线段、计算新步数、写入、恢复旧步数 |
| POST | `/calibration/pen/draw`、`/calibration/pen/apply` | 画试写网格、把选中的一格保存到档案 |
| POST | `/calibration/nib/scales`、`/calibration/nib/cross` | 画测量笔尖偏移的刻度；换笔后画十字，`check` 为真时按已存偏差补偿 |
| PUT | `/calibration/nib/offsets` | 保存各支笔的偏差 |
| POST | `/calibration/brush/draw`、`/calibration/brush/apply` | 试写三档笔锋、把选中的一档保存到档案并开启 |
| GET | `/alignment` | 纸张对位：已记录的点、计算结果、生效中的对位 |
| DELETE | `/alignment` | 清除对位 |
| PUT | `/alignment/marks/{index}` | 记录笔尖所在的对位点（0 或 1），随后抬笔 |
| POST | `/alignment/confirm` | 启用两点算出的对位 |
| POST | `/macros/{index}/run` | 执行档案中的自定义宏 |
| POST | `/jog`、`/jog/cancel`、`/zero`、`/goto-zero`、`/pen` | 点动（纸面方向）、取消点动、置零、回到零点、抬落笔 |
| POST | `/move-to`、`/move-to-start`、`/frame`、`/home` | 移动到坐标、移至书写起点或续写断点、外框试跑、硬件回零 |
| POST | `/raw`、`/unlock`、`/estop` | 原始指令、解锁、急停 |

### 其他接口

以下路径都以 `/api/v1` 开头，方法和字段见 [openapi.json](openapi.json)。

| 路径 | 用途 |
| --- | --- |
| `/health`、`/usage` | 运行状态与版本；是否已有用户数据（供首次使用引导判断，自带的演示内容不算） |
| `/tasks` | 查询后台任务；取消过时的排版 |
| `/documents` | 文稿的导入预览与拆分、解析、编辑、插图、公式识别、读音、撤销与历史版本 |
| `/photo-text` | 识别照片中的文字；识别组件是否可用 |
| `/layout`、`/layouts` | 版式预设与默认设置；排版、批量排版、页面笔画、G-code、导出 PDF / SVG |
| `/math` | 预览 LaTeX 公式 |
| `/backgrounds`、`/form-fields`、`/roster` | 底稿；识别表格空位；读取名单 |
| `/drawings` | 签名与图形素材，导入 SVG |
| `/writers`、`/glyph-template` | 书写者、字形列表与覆盖情况、单字微调；标准笔顺模板 |
| `/font-builder` | 采集表、本机构建、下载笔顺数据、Colab 任务包 |
| `/font-supplements`、`/font-autofill`、`/handwriting` | 缺字补写与恢复、自动补字、手写板录字 |
| `/copybooks` | 字帖的预览、PDF 和写字机版面 |
| `/jobs`、`/queue` | 作业的开始、暂停、续写、换笔、换纸、中止、历史与重写；书写队列 |
| `/handoff` | AI 助手送到工作台、等待打开的排版 |
| `/ai` | AI 写作的设置、密钥与生成 |
| `/phone` | 手机查看的开关、配对与移除 |
| `/storage`、`/settings` | 旧排版的占用与清理；设置备份 |
| `/updates` | 检查、下载、安装更新，更新设置与更新日志 |

其中需要留意的有：

- **版式预设**：`GET /layout/presets` 列出代码内置、`config/presets/*.json`（可选）和用户 `data/presets/*.json` 中的预设；
  `PUT /layout/presets/{id}` 与 `DELETE /layout/presets/{id}` 维护用户预设。
- **首次使用引导**：`GET /usage` 返回这份安装中是否已有用户数据，自带的演示文稿与演示笔迹不算。
- **设置备份**：`POST /settings/backup/export`、`/preview`、`/import` 分别导出、预览和导入；格式与规则见[架构说明](architecture.md#8-运行数据)。
- **书写历史**：`GET /jobs` 按时间倒序列出全部作业；`GET /jobs/{id}/rewrite` 返回重写所需的排版、文稿与页码，
  并在原文稿、字库或排版数据缺失时说明原因。两者都只读，不会启动书写。
- **只写选中的部分**：`POST /jobs` 与 `POST /machine/frame` 的 `selection` 给出一页中要写的笔画序号，不填则写整页。
- **书写队列**：`GET /queue` 与 `POST /queue` 列出与加入，`PUT /queue/order` 调整顺序，`DELETE /queue/{id}` 与 `/queue/done` 移除，
  `POST /queue/{id}/again` 重新排队，`POST /queue/{id}/start` 开始最前面的一份；规则见[架构说明](architecture.md#书写队列)。
- **识别表格空位**：`POST /form-fields` 在底稿（`background_id`）或文稿页面（`doc_id` 与 `page_index`）上找出单元格、方框和横线，
  返回建议的书写区域设置与名称；只读，不改动版面。
- **按名单批量填写**：`POST /roster` 把 `.xlsx` 或 `.csv` 读成文字表格，不保存文件；`POST /layouts/batch` 用每一行填写指定的书写区域，
  排成一份连续编号的多页排版。排版详情的 `batch` 给出每份对应的页、名单行号，以及超框、缺字、空单元格等检查结果。

## 3. 坐标约定

- **纸面坐标**：毫米，原点在纸张左上角，x 向右、y 向下。排版、预览、外框、换笔位等全部使用纸面坐标。
- **机器坐标**：GRBL 工作坐标（`G92` 置零后的 WPos）。由机台档案（`MachineProfile`）的
  `origin`（零点所在纸角）、`x_axis` / `y_axis`（机器正方向指向纸面哪一侧）、`swap_xy`、
  `invert_x/y`（镜像）、`offset_mm`（整体偏移）、`rotation_deg`（绕纸面中心旋转）共同决定；套打对位生效时，后两项改用对位结果。实现见
  `backend/inkcraft/machine/geometry.py`。点动与工作区边界只使用原点、轴向与对调，不受偏移和旋转影响。
- 前端状态中的 `page_pos` 为后端换算回纸面的笔尖位置；`wpos` 保持机器原始坐标。

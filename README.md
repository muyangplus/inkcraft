# 墨迹工坊 InkCraft

[English](README.en.md) | 简体中文

<p align="left">
  <a href="https://github.com/muyangplus/inkcraft"><img alt="GitHub" src="https://img.shields.io/badge/GitHub-muyangplus%2Finkcraft-181717?logo=github&logoColor=white"></a>
  <a href="https://github.com/muyangplus/inkcraft/stargazers"><img alt="Stars" src="https://img.shields.io/github/stars/muyangplus/inkcraft?logo=github&style=flat"></a>
  <a href="https://github.com/muyangplus/inkcraft/issues"><img alt="Issues" src="https://img.shields.io/github/issues/muyangplus/inkcraft?logo=github"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/License-Apache--2.0-blue.svg"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="Node 20+" src="https://img.shields.io/badge/Node.js-20%2B-339933?logo=nodedotjs&logoColor=white">
  <img alt="GRBL 1.1" src="https://img.shields.io/badge/GRBL-1.1-orange">
</p>

墨迹工坊是在本机运行的写字机上位机。它把 Word、PDF 和文本排版成手写风格的单线笔画，再控制 GRBL 写字机写到纸上。
笔迹来自 `.hwfont` 字库，可以用自己的手写扫描件或手写板制作。没有写字机时，可用内置的仿真机走完全部流程。

> 写字机控制、Windows 脚本和扫描件识别目前只在仿真机和合成样例上测试过，尚未在真实设备上验证。
> 首次使用真实写字机时，请守在旁边，先做外框试跑，并随时准备断电。详见[尚未验证与已知限制](docs/architecture.md#11-尚未验证与已知限制)。

## 功能

| 类别 | 可以做什么 |
| --- | --- |
| 文稿 | 导入 `.docx`、`.pdf`、`.txt`、`.md`，支持公式、表格和图表；拍照识别文字；撤销修改、恢复历史版本 |
| 排版 | 横排、竖排与信笺；按原稿位置套打；下划线、着重号、加粗；拼音标注；每页不同的版式 |
| 笔迹 | 同字多种写法、多人笔迹混写、工整度调节；自建字库、补写缺字、微调字形、生成字帖 |
| 填表 | 识别空白表格的空位、一格一字、按 Excel 或 CSV 名单批量填写、签名与图形 |
| 书写 | 外框试跑、暂停、急停、断点续写；多色笔、双面书写、只写选中部分、书写队列与历史 |
| 写字机 | 舵机、步进 Z、激光三种笔控；尺寸与落笔校准、笔尖偏移补偿、笔锋、套打对位；兼容奎享雕刻式写字机 |
| 导出 | 矢量 PDF、SVG 和 G-code |
| 扩展 | AI 助手接入（MCP）、AI 写作、手机查看进度、设置备份、Windows 自动更新 |

各项功能的用法见[使用指南](docs/user_guide.md)。

## 安装

**Windows**：从[发布页](https://github.com/muyangplus/inkcraft/releases)下载 `inkcraft-windows-portable.zip`，解压后依次双击
`安装Windows环境.bat` 和 `启动墨迹工坊.bat`，不需要预先安装 Python 或 Node.js。详见 [Windows 安装与使用](windows/README_WINDOWS.md)。

**从源码安装**：需要 Python 3.11 或更高版本、[uv](https://docs.astral.sh/uv/) 和 Node.js 20 或更高版本。

1. 下载源码并安装 Python 依赖。`ocr` 可选组件用于拍照导入、识字检查和图片公式识别；不需要时，把第三条命令换成 `uv sync`。

   ```bash
   git clone https://github.com/muyangplus/inkcraft.git
   ```

   ```bash
   cd inkcraft
   ```

   ```bash
   uv sync --all-packages --extra ocr
   ```

2. 构建工作台页面。

   ```bash
   npm --prefix frontend ci
   ```

   ```bash
   npm --prefix frontend run build
   ```

3. 启动，然后在浏览器中打开 <http://127.0.0.1:8765>。

   ```bash
   uv run python -m inkcraft
   ```

不使用 uv、修改端口或数据目录、更新到新版本，见[安装与启动](docs/getting_started.md)。

## 第一次使用

首次打开时，顶栏下方的首次使用引导会依次带你选择书写者、导入文稿、仿真试写和连接写字机，整个过程不会自动移动写字机。

换到真实写字机之前，请先阅读[写字机连接与控制](docs/machine_control.md)。

## 文档

| 想做的事 | 文档 |
| --- | --- |
| 安装、启动、更新和备份 | [安装与启动](docs/getting_started.md)、[Windows 安装与使用](windows/README_WINDOWS.md) |
| 了解工作台的各项功能和快捷键 | [使用指南](docs/user_guide.md) |
| 连接写字机、校准、处理急停和续写 | [写字机连接与控制](docs/machine_control.md) |
| 制作和补充自己的笔迹字库 | [构建笔迹字库](docs/font_building.md) |
| 接入 AI、用手机查看进度、用显卡解析 PDF | [接入 AI 助手](docs/mcp.md)、[AI 写作](docs/ai_writing.md)、[手机查看](docs/phone.md)、[MinerU 解析](docs/mineru.md) |
| 排查问题 | [常见问题](docs/troubleshooting.md) |
| 了解实现或参与开发 | [架构说明](docs/architecture.md)、[功能梳理](docs/FEATURES.md)、[参与贡献](CONTRIBUTING.md) |

完整目录、术语表和文档规范见[文档索引](docs/README.md)，各版本的改动见[更新日志](CHANGELOG.md)。

## 反馈与贡献

- 遇到问题时按[反馈问题](docs/troubleshooting.md#6-反馈问题)提交，功能建议请提交 [Issue](https://github.com/muyangplus/inkcraft/issues)。
- 欢迎参与真机实测、文档和代码，做法见[参与贡献](CONTRIBUTING.md)。
- 安全漏洞请不要公开提交，按[安全策略](SECURITY.md)私下报告。
- 服务默认只监听 `127.0.0.1`，接口没有登录验证，请勿暴露到公网。

## 许可证

本项目基于 [Apache License 2.0](LICENSE) 开源，版权声明见 [NOTICE](NOTICE)。

“奎享雕刻”为其权利人的商标。本项目独立实现兼容的 GRBL 控制方案，不包含、不分发、也不依赖其软件、组件或字体。

Copyright © 2026 [muyangplus](https://github.com/muyangplus)

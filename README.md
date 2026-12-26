# 墨迹工坊 InkCraft

[English](README.en.md) | 简体中文 | [项目主页](https://www.muyangplus.top/projects/inkcraft/)

[![最新版本](https://img.shields.io/github/v/release/muyangplus/inkcraft)](https://github.com/muyangplus/inkcraft/releases)
[![CI](https://github.com/muyangplus/inkcraft/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/muyangplus/inkcraft/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![GRBL 1.1](https://img.shields.io/badge/GRBL-1.1-orange)](https://github.com/gnea/grbl)
[![许可证：Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

墨迹工坊是在本机运行的写字机上位机。它把 Word、PDF 和文本排版成手写风格的单线笔画，再控制 GRBL 写字机写到纸上。
笔迹来自 `.hwfont` 字库，可以用自己的手写扫描件或手写板制作。没有写字机时，可用内置的仿真机走完全部流程。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/desk-dark.png">
  <img alt="工作台：一篇读书笔记排成手写风格的一页，左侧是纸张与版面设置，右侧是写字机面板" src="docs/images/desk-light.png">
</picture>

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

### Windows

1. 从[发布页](https://github.com/muyangplus/inkcraft/releases)下载 `inkcraft-windows-portable.zip` 并解压。
2. 双击 `安装Windows环境.bat`，等待安装完成。
3. 双击 `启动墨迹工坊.bat`，浏览器会自动打开工作台。

不需要预先安装 Python 或 Node.js。更新和常见问题见 [Windows 安装与使用](windows/README_WINDOWS.md)。

### 从源码安装

需要 Git、Python 3.11 或更高版本、[uv](https://docs.astral.sh/uv/) 和 Node.js 20 或更高版本。

```bash
git clone https://github.com/muyangplus/inkcraft.git
cd inkcraft
uv sync --all-packages --extra ocr
npm --prefix frontend ci
npm --prefix frontend run build
uv run python -m inkcraft
```

启动后在浏览器中打开 <http://127.0.0.1:8765>。

`ocr` 可选组件用于拍照导入、识字检查和图片公式识别，不需要时把第三条命令换成 `uv sync`。
使用 pip 安装、启动参数、更新和备份见[安装与启动](docs/getting_started.md)。

## 使用

首次打开时，页面上的引导会依次带你选择书写者、导入文稿、仿真试写和连接写字机，整个过程不会自动移动写字机。

- 换到真实写字机之前，请先阅读[写字机连接与控制](docs/machine_control.md)。
- 服务默认只监听 `127.0.0.1`，接口没有登录验证，请勿暴露到公网。

## 文档

| 文档 | 内容 |
| --- | --- |
| [安装与启动](docs/getting_started.md) | 完整的安装方式、启动参数、更新、备份和日志 |
| [使用指南](docs/user_guide.md) | 工作台各项功能的用法和快捷键 |
| [写字机连接与控制](docs/machine_control.md) | 首次连接、校准、急停和续写 |
| [构建笔迹字库](docs/font_building.md) | 制作、补充和微调自己的字库 |
| [常见问题](docs/troubleshooting.md) | 按现象查找处理办法 |
| [架构说明](docs/architecture.md) | 实现方式与已知限制 |

AI 接入、手机查看、MinerU 解析等其他文档见[文档索引](docs/README.md)，各版本的改动见[更新日志](CHANGELOG.md)。

## 参与贡献

- 反馈问题：按[反馈问题](docs/troubleshooting.md#6-反馈问题)中的步骤提交。
- 参与实测、文档或代码：见[参与贡献](CONTRIBUTING.md)。
- 报告安全漏洞：不要公开提交，按[安全策略](SECURITY.md)私下报告。
- 用着顺手的话，欢迎点个 Star。

## 许可证

本项目基于 [Apache License 2.0](LICENSE) 开源，版权声明见 [NOTICE](NOTICE)。

“奎享雕刻”为其权利人的商标。本项目独立实现兼容的 GRBL 控制方案，不包含、不分发、也不依赖其软件、组件或字体。

Copyright © 2026 [muyangplus](https://github.com/muyangplus)

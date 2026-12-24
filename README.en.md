# InkCraft

English | [简体中文](README.md)

<p align="left">
  <a href="https://github.com/muyangplus/inkcraft"><img alt="GitHub" src="https://img.shields.io/badge/GitHub-muyangplus%2Finkcraft-181717?logo=github&logoColor=white"></a>
  <a href="https://github.com/muyangplus/inkcraft/stargazers"><img alt="Stars" src="https://img.shields.io/github/stars/muyangplus/inkcraft?logo=github&style=flat"></a>
  <a href="https://github.com/muyangplus/inkcraft/issues"><img alt="Issues" src="https://img.shields.io/github/issues/muyangplus/inkcraft?logo=github"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/License-Apache--2.0-blue.svg"></a>
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="Node 20+" src="https://img.shields.io/badge/Node.js-20%2B-339933?logo=nodedotjs&logoColor=white">
  <img alt="GRBL 1.1" src="https://img.shields.io/badge/GRBL-1.1-orange">
</p>

InkCraft (墨迹工坊) is host software for writing machines (pen plotters), and it runs on your own computer. It lays out Word, PDF and text files
as single-line strokes that look handwritten, then drives a GRBL writing machine to put them on paper.
The handwriting comes from `.hwfont` handwriting fonts, which you can make from scans of your own writing or on a pen tablet.
Without a machine, you can go through the whole workflow on the built-in simulator.

> Machine control, the Windows scripts and scan recognition have so far been tested only on the simulator and with synthetic samples, not on real devices.
> When you first use a real machine, stay next to it, run a frame check first, and be ready to cut the power. See [Not yet verified, and known limitations](docs/en/architecture.md#11-not-yet-verified-and-known-limitations).

The InkCraft interface is available in Chinese only. The English documentation gives each label as it appears on screen, in 「」, followed by its meaning in English.

## Features

| Area | What you can do |
| --- | --- |
| Documents | Import `.docx`, `.pdf`, `.txt` and `.md`, including formulas, tables and charts; recognize text in photos; undo changes and restore earlier versions |
| Layout | Horizontal and vertical writing, and letter paper; write at the positions of the original document; underline, emphasis dots and bold; pinyin annotations; different page styles for different pages |
| Handwriting | Several forms of the same character, several people's handwriting in one document, adjustable neatness; build your own font, add missing characters, adjust glyphs, generate copybooks |
| Forms | Detect the blanks in an empty form, write one character per box, fill in forms in bulk from an Excel or CSV roster, add signatures and drawings |
| Writing | Frame check, pause, emergency stop, resume from a checkpoint; multiple pens, double-sided writing, writing only a selection, writing queue and history |
| Machine | Servo, stepper Z and laser pen control; size and pen-down calibration, nib offset compensation, brush effect, paper alignment; works with machines made for KuiXiang (奎享雕刻) |
| Export | Vector PDF, SVG and G-code |
| Extras | AI assistant access (MCP), AI writing, progress on your phone, settings backup, automatic updates on Windows |

The [User guide](docs/en/user_guide.md) explains how to use each feature.

## Installation

**Windows**: download `inkcraft-windows-portable.zip` from the [releases page](https://github.com/muyangplus/inkcraft/releases), extract it, then double-click
`安装Windows环境.bat` (install) and `启动墨迹工坊.bat` (start), in that order. You do not need to install Python or Node.js first. See [Installing and using InkCraft on Windows](windows/README_WINDOWS.en.md).

**From source**: you need Python 3.11 or later, [uv](https://docs.astral.sh/uv/) and Node.js 20 or later.

1. Get the source code and install the Python dependencies. The optional `ocr` component is used for photo import, the legibility check and recognizing formulas in images. If you do not need it, replace the third command with `uv sync`.

   ```bash
   git clone https://github.com/muyangplus/inkcraft.git
   ```

   ```bash
   cd inkcraft
   ```

   ```bash
   uv sync --all-packages --extra ocr
   ```

2. Build the workbench page.

   ```bash
   npm --prefix frontend ci
   ```

   ```bash
   npm --prefix frontend run build
   ```

3. Start InkCraft, then open <http://127.0.0.1:8765> in a browser.

   ```bash
   uv run python -m inkcraft
   ```

To install without uv, change the port or data directory, or update to a new version, see [Installation and startup](docs/en/getting_started.md).

## First use

The first time you open InkCraft, a first-use guide below the top bar takes you through choosing a writer, importing a document, a trial run on the simulator and connecting a machine. It never moves the machine by itself.

Before you switch to a real machine, read [Connecting and controlling the machine](docs/en/machine_control.md).

## Documentation

| What you want to do | Document |
| --- | --- |
| Install, start, update and back up | [Installation and startup](docs/en/getting_started.md), [Installing and using InkCraft on Windows](windows/README_WINDOWS.en.md) |
| Learn the workbench features and shortcuts | [User guide](docs/en/user_guide.md) |
| Connect and calibrate a machine, handle emergency stops and resume writing | [Connecting and controlling the machine](docs/en/machine_control.md) |
| Make and extend your own handwriting font | [Building a handwriting font](docs/en/font_building.md) |
| Connect AI, follow progress on a phone, parse PDFs on a GPU | [Connecting an AI assistant](docs/en/mcp.md), [AI writing](docs/en/ai_writing.md), [Phone view](docs/en/phone.md), [Parsing with MinerU](docs/en/mineru.md) |
| Solve a problem | [Troubleshooting](docs/en/troubleshooting.md) |
| Understand the implementation or contribute | [Architecture](docs/en/architecture.md), [Feature map](docs/en/FEATURES.md), [Contributing](CONTRIBUTING.en.md) |

The [documentation index](docs/en/README.md) has the full list and a glossary. The [changelog](CHANGELOG.md) (in Chinese) lists the changes in each version.

## Feedback and contributions

- To report a problem, follow [Reporting a problem](docs/en/troubleshooting.md#6-reporting-a-problem). To suggest a feature, open an [Issue](https://github.com/muyangplus/inkcraft/issues).
- Help with testing on real machines, documentation and code is welcome; see [Contributing](CONTRIBUTING.en.md).
- Do not report security vulnerabilities in public. Report them privately as described in the [Security policy](SECURITY.en.md).
- By default the service listens only on `127.0.0.1`. The API has no login, so do not expose it to the internet.

## License

This project is open source under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for the copyright notice.

“奎享雕刻” (KuiXiang) is a trademark of its owner. This project is an independent implementation of a compatible GRBL control scheme. It does not contain, distribute or depend on KuiXiang software, components or fonts.

Copyright © 2026 [muyangplus](https://github.com/muyangplus)

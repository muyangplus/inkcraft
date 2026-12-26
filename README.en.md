# InkCraft

English | [简体中文](README.md) | [Project page (Chinese)](https://www.muyangplus.top/projects/inkcraft/)

[![Latest release](https://img.shields.io/github/v/release/muyangplus/inkcraft)](https://github.com/muyangplus/inkcraft/releases)
[![CI](https://github.com/muyangplus/inkcraft/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/muyangplus/inkcraft/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![GRBL 1.1](https://img.shields.io/badge/GRBL-1.1-orange)](https://github.com/gnea/grbl)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

InkCraft (墨迹工坊) is host software for writing machines (pen plotters), and it runs on your own computer. It lays out Word, PDF and text files
as single-line strokes that look handwritten, then drives a GRBL writing machine to put them on paper.
The handwriting comes from `.hwfont` handwriting fonts, which you can make from scans of your own writing or on a pen tablet.
Without a machine, you can go through the whole workflow on the built-in simulator.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/desk-dark.png">
  <img alt="The workbench: reading notes laid out as a handwritten page, with paper settings on the left and the machine panel on the right" src="docs/images/desk-light.png">
</picture>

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

### Windows

1. Download `inkcraft-windows-portable.zip` from the [releases page](https://github.com/muyangplus/inkcraft/releases) and extract it.
2. Double-click `安装Windows环境.bat` (install) and wait for it to finish.
3. Double-click `启动墨迹工坊.bat` (start). The workbench opens in your browser.

You do not need to install Python or Node.js first. For updates and common problems, see [Installing and using InkCraft on Windows](windows/README_WINDOWS.en.md).

### From source

You need Git, Python 3.11 or later, [uv](https://docs.astral.sh/uv/) and Node.js 20 or later.

```bash
git clone https://github.com/muyangplus/inkcraft.git
cd inkcraft
uv sync --all-packages --extra ocr
npm --prefix frontend ci
npm --prefix frontend run build
uv run python -m inkcraft
```

Then open <http://127.0.0.1:8765> in a browser.

The optional `ocr` component is used for photo import, the legibility check and recognizing formulas in images. If you do not need it, replace the third command with `uv sync`.
For installing with pip, startup options, updates and backups, see [Installation and startup](docs/en/getting_started.md).

## Usage

The first time you open InkCraft, an on-screen guide takes you through choosing a writer, importing a document, a trial run on the simulator and connecting a machine. It never moves the machine by itself.

- Before you switch to a real machine, read [Connecting and controlling the machine](docs/en/machine_control.md).
- By default the service listens only on `127.0.0.1`. The API has no login, so do not expose it to the internet.

## Documentation

| Document | Contents |
| --- | --- |
| [Installation and startup](docs/en/getting_started.md) | All installation methods, startup options, updates, backups and logs |
| [User guide](docs/en/user_guide.md) | How to use each workbench feature, and shortcuts |
| [Connecting and controlling the machine](docs/en/machine_control.md) | First connection, calibration, emergency stops and resuming |
| [Building a handwriting font](docs/en/font_building.md) | Making, extending and adjusting your own font |
| [Troubleshooting](docs/en/troubleshooting.md) | Solutions listed by symptom |
| [Architecture](docs/en/architecture.md) | How it is implemented, and known limitations |

For the other documents, such as AI access, phone view and parsing with MinerU, see the [documentation index](docs/en/README.md). The [changelog](CHANGELOG.md) (in Chinese) lists the changes in each version.

## Contributing

- Report a problem: follow the steps in [Reporting a problem](docs/en/troubleshooting.md#6-reporting-a-problem).
- Help with testing, documentation or code: see [Contributing](CONTRIBUTING.en.md).
- Report a security vulnerability: do not post it in public; report it privately as described in the [Security policy](SECURITY.en.md).
- If InkCraft helps you, a star is welcome.

## License

This project is open source under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for the copyright notice.

“奎享雕刻” (KuiXiang) is a trademark of its owner. This project is an independent implementation of a compatible GRBL control scheme. It does not contain, distribute or depend on KuiXiang software, components or fonts.

Copyright © 2026 [muyangplus](https://github.com/muyangplus)

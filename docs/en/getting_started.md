# Installation and startup

English | [简体中文](../getting_started.md)

This document explains how to install InkCraft from source, start it, configure it, update it and back it up. For the Windows portable package, see
[Installing and using InkCraft on Windows](../../windows/README_WINDOWS.en.md).

## 1. Requirements

| Item | Requirement | Notes |
| --- | --- | --- |
| Python | 3.11 or later | Managing it with [uv](https://docs.astral.sh/uv/) is recommended |
| Node.js | 20 or later | Used only to build the workbench page |
| GPU | Optional | Only [parsing with MinerU](mineru.md) needs an NVIDIA GPU; 8 GB of video memory or more is recommended |

Word documents, including formulas, are parsed by a built-in parser. You do not need pandoc or LibreOffice.

## 2. Installation

### With uv

```bash
git clone https://github.com/muyangplus/inkcraft.git
cd inkcraft
uv sync --all-packages --extra ocr
npm --prefix frontend ci
npm --prefix frontend run build
```

The last three commands install the Python dependencies, install the frontend dependencies and build the workbench page. Run all later commands in this document in the root directory of the repository, `inkcraft`.

The optional `ocr` component is used for photo import, the legibility check when building a font, and recognizing formulas in images. If you do not need it, replace `uv sync --all-packages --extra ocr` with `uv sync`.

### With pip

If you do not use uv, replace the `uv sync` command above with:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e packages/hwfont_sdk -e "backend[ocr]" -e "colab_builder[ocr]"
```

In PowerShell on Windows, the second command is `.venv\Scripts\Activate.ps1` instead. Installing the `ocr` component with pip requires Python 3.11 or 3.12. If you do not need it, leave out both occurrences of `[ocr]`, and this limit does not apply.

After installing this way, activate `.venv` first and drop the leading `uv run` from every command in the documentation.

## 3. Startup

```bash
uv run python -m inkcraft
```

Then open <http://127.0.0.1:8765> in a browser. If the home page returns 404, the workbench page has not been built yet.

### Startup options

| Option | Environment variable | Description |
| --- | --- | --- |
| `--host` | `INKCRAFT_HOST` | Address to listen on, `127.0.0.1` by default. Read [Using InkCraft safely](../../SECURITY.en.md#using-inkcraft-safely) before changing it |
| `--port` | `INKCRAFT_PORT` | Port, `8765` by default |
| `--auto-port` | — | If the port is in use, use the next free port |
| `--open-browser` | — | Open a browser after startup |
| `--fonts-dir` | `INKCRAFT_FONTS_DIR` | Handwriting font directory, `fonts/` by default |
| `--data-dir` | `INKCRAFT_DATA_DIR` | Runtime data directory, `data/` by default |
| `--mock-speed` | `INKCRAFT_MOCK_SPEED` | Speed multiplier of the simulator, `10` by default |
| `--no-mcp` | `INKCRAFT_MCP=0` | Turn off the MCP service for AI assistants |
| `--log-level` | — | Terminal log level, `info` by default |

These settings are available only as environment variables:

| Environment variable | Description |
| --- | --- |
| `INKCRAFT_UPDATE_CHECK=0` | Turn off background update checks. You can also do this in 「设置 → 更新与帮助」 (Settings → Updates and help) |
| `INKCRAFT_ALLOWED_ORIGINS` | Additional web origins allowed to access the API, separated by commas. See [Using InkCraft safely](../../SECURITY.en.md#using-inkcraft-safely) |
| `INKCRAFT_STROKE_DATA_URL` | Download address of the standard stroke-order data. See [Building a handwriting font](font_building.md#standard-stroke-order-data) |
| `INKCRAFT_MINERU_PYTHON` | Path of the Python in the MinerU environment. See [Parsing with MinerU](mineru.md#2-configuration) |
| `INKCRAFT_ROOT_DIR` | Root directory of the program. It is detected automatically and rarely needs to be set |

You can also put environment variables in a `.env` file in the root directory of the repository, one `NAME=value` per line. Variables already set in the system take precedence over `.env`, and startup options take precedence over environment variables.
`.env` is not read when you start the backend directly with `uvicorn`.

## 4. First use

The first time you open a fresh installation, a first-use guide below the top bar takes you through choosing a writer, importing a document, a trial run on the simulator and connecting a machine. Each step is ticked off when it is done.
You can skip the guide at any time and reopen it later in 「设置 → 更新与帮助」 (Settings → Updates and help). It never connects or moves the machine by itself.

To go through the workflow on the simulator without the guide:

1. Open 「设置 → 仿真与演示」 (Settings → Simulation and demo) and turn on demo mode. It provides demo writers, page styles and sample documents, and switches to the simulator.
2. Choose a writer, then import a file or type some text, and wait for the layout to finish.
3. In the 「写字机」 (Machine) panel on the right, click 「连接」 (Connect) and set the zero point.
4. In the control bar at the bottom, click 「外框试跑」 (Frame check) and then 「开始书写」 (Start writing).

To switch to a real machine, disconnect first, change the serial port from 「仿真机」 (Simulator) to 「自动识别串口」 (Detect the serial port automatically), then follow [First connection](machine_control.md#1-first-connection).

## 5. Updating

- **Windows portable package**: updates automatically by default. See [Installing and using InkCraft on Windows](../../windows/README_WINDOWS.en.md#4-updating).
- **Installed from source**: InkCraft tells you about new versions but does not install them. To update, close InkCraft and run:

  ```bash
  git pull
  uv sync --all-packages --extra ocr
  npm --prefix frontend ci
  npm --prefix frontend run build
  ```

  If you installed without the `ocr` component or with pip, replace the second command with the installation command you used.

## 6. Data and backups

By default, runtime data is stored in `data/`. This includes documents, layouts, machine profiles and job records. [Architecture](architecture.md#8-runtime-data) describes each directory.
Handwriting fonts are in `fonts/`.

### Settings backup

Use a settings backup when you change computers or reinstall:

1. On the old computer, open 「设置 → 备份」 (Settings → Backup) and click 「导出备份」 (Export backup). You get a file named `inkcraft-settings-<date>.json`.
2. On the new computer, open the same page, click 「从备份导入…」 (Import from backup…) and choose the file.
3. Check what will be added, overwritten and skipped. For each item with the same name but different contents, choose whether to overwrite it, keep both or not import it.
4. Confirm to write the changes. Existing items that are not in the backup are not deleted.

| Included | Not included |
| --- | --- |
| Machine profiles (with custom start and end code and macros), and which machine is in use | Documents, handwriting fonts, signatures and drawings, background images |
| Page style presets and personal templates | Job records, and content filled in from a roster |
| Appearance and colors | Serial port, update settings, reminder settings, window and panel state |
| The switch for cleaning up old layouts automatically | AI writing key and settings, `.env` and `config/` |

Imported machine parameters affect how a real machine moves. Check them and run a frame check before writing. You cannot import while writing, while paused or while the machine is moving.

### Full backup

Documents and handwriting fonts are not part of a settings backup. For a full backup, close InkCraft and copy both `data/` and `fonts/`.
`data/` may contain your AI writing key. Before you share it with anyone, clear the key in 「AI 写作设置」 (AI writing settings).

## 7. Logs

Logs are stored in `data/logs/inkcraft-<date>.jsonl`, with one file per day and one JSON object per line. The latest 14 files are kept.

- **Included**: program warnings and error stack traces, job progress, alarms and emergency stops, machine state changes and the results of background tasks.
- **Not included**: line-by-line serial communication and web access records. To see serial communication, open 「日志」 (Log) at the bottom left of the workbench.

Logs may contain file names, document identifiers and local paths. Check them before you attach them to a report.

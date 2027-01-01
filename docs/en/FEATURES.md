# Feature map

English | [简体中文](../FEATURES.md)

This document helps maintainers find code and API routes. For how to use the features, see the [User guide](user_guide.md). For data formats, the processing pipeline and design conventions, see [Architecture](architecture.md).
[openapi.json](../openapi.json) is authoritative for API fields, and terms are defined in the [glossary](README.md#glossary).

## 1. Modules

| Module | Directory | Main functions |
| --- | --- | --- |
| Handwriting font SDK | `packages/hwfont_sdk` | Reading, writing and verifying `.hwfont` files (SQLite + HWS1 stroke encoding), with several variants per character |
| Backend entry point | `backend/inkcraft/__main__.py` | `python -m inkcraft`; reads `.env` and `config/mineru.env`; can choose a free port (`--auto-port`) and open a browser (`--open-browser`) |
| Configuration | `backend/inkcraft/config.py` | Directories and environment variables (`INKCRAFT_*`, also accepts the old `HANDWRITE_*`) |
| API | `backend/inkcraft/api` | FastAPI REST (`/api/v1`) + WebSocket telemetry, Contract v1 Pydantic models |
| Persistence | `backend/inkcraft/core` | SQLite (documents, layouts, jobs, checkpoints, machine profiles), document history, writing queue, signatures and drawings, event bus, background tasks, page style preset files, settings backup, cleanup of old layouts, logs |
| Document parsing | `backend/inkcraft/docparse` | DOCX (with OMML formulas, tables and charts), PDF (MinerU / PyMuPDF), TXT/MD (UTF-8/GBK detected automatically), formula OCR, text recognition in photos, detecting the blanks in a form, reading rosters |
| Layout | `backend/inkcraft/layout` | Reflow (horizontal / vertical), overlay, letter-paper lines, underline / emphasis dots / bold, pinyin, writing regions, page rules, single-line LaTeX formulas, hand-drawn tables and charts, human-like variation, assigning pens by content, filling in forms from a roster, copybooks; signatures and SVG line art (`svg_import.py`, route `/drawings`); exporting layouts as PDF / SVG, with each pen in its own color and without preview-only ruled lines (`vector_export.py`, route `GET /layouts/{id}/export`) |
| Writers | `backend/inkcraft/writers` | Hot-pluggable registry of handwriting fonts, variant selector, mixed handwriting, Hershey single-line fallback, saving and restoring written-in and generated characters, progress of pen tablet entry (route `/handwriting`) |
| G-code | `backend/inkcraft/gcode` | RDP simplification, path optimization for the shortest writing time (optionally keeping the stroke order), batching by pen, servo / stepper Z / laser pen control, nib offset compensation per pen, stepper Z brush effect (`brush.py`), pauses after lowering and before raising the pen, custom start and end code, frame check |
| Machine adaptation | `backend/inkcraft/machine` | Page ↔ machine coordinate conversion (with rotation), serial port detection, reading, writing and checking firmware settings (`$$`); works with KuiXiang-style control schemes (see [Connecting and controlling the machine](machine_control.md)) |
| GRBL control | `backend/inkcraft/grbl` | 128-byte character-counting flow control, status parsing (with inch conversion), pause / pen change / resume, automatic stop for pen changes, emergency stop, resuming from a checkpoint after an interruption, MockGrbl simulation |
| Updates | `backend/inkcraft/update` | Checking GitHub for new versions, downloading over the fastest line among the website, GitHub and mirrors, and verifying against the checksum published on GitHub; the start script installs them before the service starts (`python -m inkcraft.update`) and restores the old version on failure |
| AI access | `backend/inkcraft/mcp_server` | MCP tools (`/mcp` and a stdio relay) that lay out documents through the REST API and send them to the workbench; cannot start writing (see [Connecting an AI assistant](mcp.md)) |
| AI writing | `backend/inkcraft/ai_writing` | Drafting and editing documents with the user's own model service, over OpenAI-compatible and Anthropic APIs; off by default (see [AI writing](ai_writing.md)) |
| Phone view | `backend/inkcraft/phone` | A phone page on its own port: pairing by QR code, progress, pause, emergency stop; off by default, cannot start writing (see [Phone view](phone.md)) |
| Frontend | `frontend/src` | React + Zustand + Canvas 2D workbench: document, paper and handwriting as the main path, forms and fine-tuning optional; canvas preview and stroke preview, machine panel and writing control bar |
| Font building | `colab_builder/hwbuilder` | Generating collection sheets, cutting characters out of scans, recovering stroke order, training on the user's computer, pen tablet entry, writing in and generating missing characters, quality and legibility checks, export |
| Windows packaging | `windows/`, `*.bat`, `scripts/package_windows_bundle.py` | One-click install and start, MinerU GPU environment, portable package |

## 2. Machine routes (`/api/v1/machine`)

| Method | Path | Description |
| --- | --- | --- |
| GET | `/ports` | List serial ports, with the adapter type and the recommended port (`recommended`) |
| GET | `/status` | Snapshot of the current state (same as `machine.status` over WebSocket) |
| GET / PUT | `/profiles`, `/profiles/{id}` | Machine profiles |
| POST | `/connect`, `/disconnect` | With `port` set to `auto`, CH340/CP210x/FTDI and similar adapters are detected; `$$` is read after connecting |
| GET / PUT | `/grbl-settings` | Read the firmware's `$$` (with version, inch reporting and warnings) / write `$N=value` |
| GET | `/calibration` | Calibration information: range of line lengths, firmware steps, test levels, patterns already drawn |
| POST | `/calibration/size/draw`, `/calibration/size/preview`, `/calibration/size/apply`, `/calibration/size/restore` | Draw the standard lines, calculate new steps, write them, restore the old steps |
| POST | `/calibration/pen/draw`, `/calibration/pen/apply` | Draw the test grid, save the chosen cell to the profile |
| POST | `/calibration/nib/scales`, `/calibration/nib/cross` | Draw the scales for measuring nib offsets; draw a cross after changing pens, compensated with the saved offset when `check` is true |
| PUT | `/calibration/nib/offsets` | Save the offset of each pen |
| POST | `/calibration/brush/draw`, `/calibration/brush/apply` | Write three levels of the brush effect, save the chosen level to the profile and turn it on |
| GET | `/alignment` | Paper alignment: recorded points, calculated result, alignment in effect |
| DELETE | `/alignment` | Clear the alignment |
| PUT | `/alignment/marks/{index}` | Record the nib position as alignment point 0 or 1, then raise the pen |
| POST | `/alignment/confirm` | Turn on the alignment calculated from the two points |
| POST | `/macros/{index}/run` | Run a custom macro from the profile |
| POST | `/jog`, `/jog/cancel`, `/zero`, `/goto-zero`, `/pen` | Jog (in page directions), cancel jogging, set zero, return to zero, raise or lower the pen |
| POST | `/move-to`, `/move-to-start`, `/frame`, `/home` | Move to coordinates, move to the start of writing or the checkpoint to resume from, frame check, hardware homing |
| POST | `/raw`, `/unlock`, `/estop` | Raw command, unlock, emergency stop |

### Other routes

All the paths below start with `/api/v1`. For methods and fields, see [openapi.json](../openapi.json).

| Path | Purpose |
| --- | --- |
| `/health`, `/usage` | Service status and version; whether user data already exists (for the first-use guide; the bundled demo content does not count) |
| `/tasks` | Query background tasks; cancel outdated layout tasks |
| `/documents` | Import preview and splitting, parsing, editing, pictures, formula recognition, readings, undo and history of documents |
| `/photo-text` | Recognize the text in photos; whether the recognition component is available |
| `/layout`, `/layouts` | Page style presets and default settings; layout, batch layout, page strokes, G-code, PDF / SVG export |
| `/math` | Preview a LaTeX formula |
| `/backgrounds`, `/form-fields`, `/roster` | Backgrounds; detecting the blanks in a form; reading a roster |
| `/drawings` | Signatures and drawings, SVG import |
| `/writers`, `/glyph-template` | Writers, glyph lists and coverage, adjusting single characters; standard stroke-order templates |
| `/font-builder` | Collection sheets, building on this computer, downloading stroke-order data, Colab bundle |
| `/font-supplements`, `/font-autofill`, `/handwriting` | Writing in missing characters and restoring, generating missing characters, pen tablet entry |
| `/copybooks` | Copybook preview, PDF and layout for the machine |
| `/jobs`, `/queue` | Starting, pausing, resuming, pen and paper changes, aborting, history and writing again; the writing queue |
| `/handoff` | The layout an AI assistant sent to the workbench, waiting to be opened |
| `/ai` | Settings, key and generation for AI writing |
| `/phone` | Turning phone view on and off, pairing and removing phones |
| `/storage`, `/settings` | Space used by old layouts and cleanup; settings backup |
| `/updates` | Checking, downloading and installing updates, update settings and the changelog |

These need some explanation:

- **Page style presets**: `GET /layout/presets` lists the presets built into the code, in `config/presets/*.json` (optional) and in the user's `data/presets/*.json`.
  `PUT /layout/presets/{id}` and `DELETE /layout/presets/{id}` maintain the user's presets.
- **First-use guide**: `GET /usage` returns whether this installation already has user data. The bundled demo documents and handwriting do not count.
- **Settings backup**: `POST /settings/backup/export`, `/preview` and `/import` export, preview and import. For the format and rules, see [Architecture](architecture.md#8-runtime-data).
- **Writing history**: `GET /jobs` lists all jobs, newest first. `GET /jobs/{id}/rewrite` returns the layout, document and page numbers needed to write again,
  and explains why if the original document, font or layout data is missing. Both are read-only and never start writing.
- **Writing only a selection**: `selection` in `POST /jobs` and `POST /machine/frame` gives the numbers of the strokes to write on one page. Without it, the whole page is written.
- **Writing queue**: `GET /queue` and `POST /queue` list and add, `PUT /queue/order` changes the order, `DELETE /queue/{id}` and `/queue/done` remove,
  `POST /queue/{id}/again` queues an entry again, and `POST /queue/{id}/start` starts the first entry. For the rules, see [Architecture](architecture.md#writing-queue).
- **Detecting blanks in a form**: `POST /form-fields` finds cells, boxes and lines in a background (`background_id`) or a document page (`doc_id` and `page_index`),
  and returns suggested writing region settings and names. It is read-only and does not change the page.
- **Filling in forms from a roster**: `POST /roster` reads an `.xlsx` or `.csv` file into a table of text without saving the file. `POST /layouts/batch` fills the given writing regions with each row
  and produces one multi-page layout with continuous numbering. `batch` in the layout details gives the pages and roster row of each copy, and the results of checks such as overflow, missing characters and empty cells.

## 3. Coordinate conventions

- **Page coordinates**: millimeters, with the origin at the top-left corner of the paper, x to the right and y down. Layout, preview, the frame, the pen-change position and so on all use page coordinates.
- **Machine coordinates**: GRBL work coordinates (WPos after zeroing with `G92`). They are determined by these fields of the machine profile (`MachineProfile`):
  `origin` (which paper corner is the zero point), `x_axis` / `y_axis` (which side of the page the positive machine directions point to), `swap_xy`,
  `invert_x/y` (mirroring), `offset_mm` (overall offset) and `rotation_deg` (rotation around the center of the page). While a paper alignment is in effect, its result replaces the last two. The implementation is in
  `backend/inkcraft/machine/geometry.py`. Jogging and the work area limits use only the origin, axis directions and swapping, and are not affected by offset and rotation.
- `page_pos` in the frontend state is the nib position converted back to the page by the backend; `wpos` stays in raw machine coordinates.

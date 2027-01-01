# Architecture

English | [简体中文](../architecture.md)

This document explains how the modules work together, which formats data passes through, and which conventions must not be broken when making changes. It describes the current implementation.
[openapi.json](../openapi.json) is authoritative for API fields. For modules and where their code is, see the [Feature map](FEATURES.md); for terms, see the [glossary](README.md#glossary).

## 1. Overall structure

```mermaid
flowchart LR
    subgraph Builder["Font building (on your computer or in Google Colab)"]
        C1["Collection sheets"] --> C2["Straighten scans, cut out characters"] --> C3["Recover stroke order, train"] --> C4["Quality and legibility checks"]
        C5["Pen tablet entry"] --> C4
    end

    subgraph Local["Host computer"]
        UI["Workbench in the browser"] <--> API["FastAPI backend"]
        API --> PARSE["docparse<br/>parse to DocIR"]
        PARSE --> COMP["layout<br/>single-line strokes (page coordinates)"]
        COMP --> GCODE["gcode<br/>path optimization, coordinate conversion"]
        GCODE --> GRBL["grbl<br/>flow control and job control"]
        AI["AI assistant"] -- MCP --> API
    end

    C4 -- ".hwfont" --> COMP
    GRBL <-- "USB serial" --> ARM["GRBL writing machine"]
```

- The backend is a single FastAPI process that listens on `127.0.0.1:8765` by default. It serves the frontend page, the REST API (`/api/v1`), WebSocket (`/ws/telemetry`) and MCP (`/mcp`).
- Slow operations do not occupy the API thread, so that they cannot block an emergency stop:

  | Operation | Where it runs |
  | --- | --- |
  | Layout | 4 worker threads. With many strokes, up to 4 worker processes (no more than the number of CPU cores minus one) also optimize paths page by page. If processes are not available, it falls back to a single process with the same result |
  | Import preview, formula recognition, generating collection sheets and so on | One separate thread, one after another |
  | Reading and changing documents | Another separate thread, one after another, so that changes do not overwrite each other |
  | MinerU | A separate subprocess, only one at a time |
  | Sending to and receiving from GRBL | Dedicated threads |

  Whether to use worker processes depends on the total number of strokes on all pages except the largest: they are started at 3000 strokes, and used from 500 strokes if they are already running (`core/page_export.py`).
  Outdated layouts are canceled with `DELETE /api/v1/tasks/{task_id}`. Only layout tasks can be canceled.

- Dependencies run `api → core / layout / gcode / grbl / machine → hwfont_sdk`. Lower layers do not import `inkcraft.api.app`.

## 2. The `.hwfont` handwriting font

Each writer has one SQLite file, which is read-only during layout. Only writing in missing characters, generating characters and adjusting single glyphs change an existing font (see section 10). `packages/hwfont_sdk` reads and writes the file.

| Item | Convention |
| --- | --- |
| File identification | `application_id = 0x48574654`, `user_version = 1` |
| Tables | `meta`, `glyphs`, `variants`, `kerning`, `variant_assets`, and the view `v_coverage` |
| Glyph coordinates | Integers `0..1000`; default baseline `y = 800`, `x_height` 440, `cap_height` 680, advance width 1000 |
| Strokes | Single-line polylines in stroke order; the order of the points is the writing direction |
| Verification | `content_sha256` covers all glyphs and variants; `verify()` runs on import |

**HWS1 stroke encoding**: the header `HWS1`, flags (bit0: has pressure, bit1: has time) and the number of strokes (1–64). Each stroke then has its number of points (at least 2),
the starting point (two little-endian `u16`), the differences of the remaining points (zigzag varint), and optionally pressure and time.

**Mark for generated characters**: `glyphs.note = 'auto_generated'` means that the whole character was generated automatically. `note` is an existing column that used to be empty, so the format version is unchanged and old programs read the file as before. It is not part of `content_sha256`.
Variations generated from handwritten characters to reach the number of variants (`source = generated`) do not have this mark.

**The original before adjustment**: the first time a variant is adjusted, its whole original row is saved in the additional table `variant_originals`, which is exported and imported with the font. The table is deleted once everything has been restored. Old programs ignore it.

**Loading**: `WriterRegistry` scans `fonts/` and watches for file changes, so adding, replacing and deleting fonts needs no restart. If several files have the same `writer_id`, the newest is used. Importing a new font of the same writer replaces the old file. If the file name is the same as another writer's font, a number is added and nothing is overwritten. If you build a font in the workbench with an existing name, the new one is called “name (2)” and the old one is kept.

**Choosing glyphs**: by default a variant is drawn at random by weight and quality, avoiding the 3 used most recently. Taking turns, or the least recently used, can be chosen instead. Missing characters are left blank by default; they can also use the built-in single-line glyphs, be skipped or be drawn as boxes. With mixed handwriting, a writer is first chosen by weight for each character.

## 3. Document parsing

Every format is converted to `DocIR` (its block types include headings, paragraphs, list items, formulas, tables, pictures, charts, captions, headers and footers). Later steps read only `DocIR`.

| Format | How it is handled |
| --- | --- |
| DOCX | Built-in parser (python-docx + lxml) with support for OMML formulas, tables and charts; does not depend on pandoc or LibreOffice |
| PDF | MinerU's `pipeline` backend if installed, otherwise PyMuPDF with paragraphs rebuilt; recognizing formulas in images needs the optional `ocr` dependency |
| TXT / MD | UTF-8, UTF-16 with BOM and GB18030 are detected automatically |

Photos are recognized by `docparse/photo_text.py`. The result is plain text, not `DocIR`: the user first corrects it against the photo, and a document is then created as from ordinary text.

- It uses the PP-OCR models that come with the optional `ocr` dependency and runs on the user's computer. The server saves neither photos nor text. For scanned PDFs, the frontend borrows the import preview to get images page by page, and deletes it afterwards.
- By default the recognizer drops lines with a confidence below 0.5. Here they are all kept and marked in the interface, so that text does not go missing unnoticed.
- The whole image is first leveled by the slant of its lines, then text boxes side by side are merged into one line. A first-line indent, a previous line that is clearly not full, larger line spacing, a change of text size and list numbering all count as a new paragraph. Other line breaks are simply joined.
- Only single-column horizontal text is handled. Vertical text, columns, tables and formulas cannot be reproduced. The recognizer often loses spaces in English.

MinerU parses in chunks of 10 pages by default, one after another. If a chunk fails, it is split in half and retried with a lower video memory budget, then on the CPU. If MinerU fails altogether, PyMuPDF is used.
vLLM-type backends are not used, because they reserve a proportion of video memory in advance.

Always read pictures with `upright_rgb` in `docparse/images.py`, which turns them as they were taken and puts transparent areas on white; use `upright_size` if only the size is needed. If a PDF page is rotated, `remove_rotation` is called before parsing, so that coordinates match the page as it is seen.

Emphasis is stored in `bold`, `italic`, `underline` and `dots` (emphasis dots) of `TextInline`, and specified readings in `pinyin`.

- **Source**: for DOCX, the formatting of the text itself and of character styles (including parent styles) is read; the underline of hyperlinks does not count. TXT / MD and the editor use the notation below. Bold in PDFs is not kept.
- **Notation**: `**bold**`, `*italic*`, `<u>underline</u>`, `<em>emphasis dots</em>`, `<ruby>行<rt>háng</rt></ruby>`; `\*` and `\<` stand for the symbols themselves.
  A `*` directly next to a letter or digit is treated as a multiplication sign, so `5*3*2` is not affected. Use `<b>` for bold in such places.
- **Two implementations**: `docparse/inline_format.py` and `components/editor/inlineFormat.ts` in the frontend must follow the same rules, and share the test cases in `tests/golden/inline_format.json`. This notation is not parsed in the text of writing regions.

Tables are written in Markdown as pipe tables: a pipe inside a cell is written as `\|` and a line break as `<br>`. Merged cells and column widths cannot be shown this way, so the `hw:table` comment before the table records the block identifier `id`,
and they are taken back from the original table when saving. This no longer happens once the number of rows or columns has changed.

## 4. Layout

`compose_document(doc, reader, config)` is a pure function: the same input gives the same output, point by point. Random variation is derived from the seed and the scope (page, line, character), without a global random number generator.

- **Reflow (`reflow`, 「智能重排」 on screen)**: Chinese line-breaking rules, alignment to ruled lines or squares, control of widows and orphans, automatic page breaks. It supports writing regions, page rules that differ by page and automatic text size.
- **Vertical writing (`text.writing_direction = "vertical"`, `horizontal` by default)**: reflow only; see “Vertical writing and letter paper” below.
- **Overlay (`overlay`, 「原稿套打」 on screen)**: strokes are placed where they are in the original document. The whole page can be shifted, rotated and scaled, and each block adjusted separately.
- **Formulas**: a subset of LaTeX → syntax tree → box model → single-line strokes. Characters use the current writer's glyphs where possible. Unsupported commands are written out as they are, without a warning.
  In horizontal writing, a display formula is followed by the same space as a paragraph. On ruled and squared paper it takes up whole lines (`ruled_formula_slot`), and is centered between the text above and below when the next paragraph is plain text and pinyin is off.
- **Tables and charts**: lines are made to look hand-drawn; bars and sectors are filled with hatching. These strokes are marked `reversible` and may be written backwards.
- **Neatness (`neatness`)**: controls both the amount of jitter and how much strokes are joined. Lower values are messier.
- **Detecting blanks in a form (`docparse/form_fields.py`, route `POST /form-fields`)**: horizontal and vertical lines are found in the background image by comparing them with the paper color on both sides, so colored backgrounds and uneven light do not matter. Rectangles enclosed by lines become cells, and a cell is blank if nothing is printed in it.
  The space after or below a “label:”, underlines and dotted lines also count as blanks. Small boxes of equal width are merged into one region with one character per box, and evenly spaced lines without labels of their own into one multi-line region. A tilt of up to 3° is corrected before detection, but the regions themselves are upright. Names come from the text of the PDF, which is stored in `.chars.json` next to the image when a PDF background is uploaded.
  The route only makes suggestions. Regions are created after the user confirms them on the canvas.
- **One character per box**: `box_columns` and `box_rows` divide a region into equal boxes. Characters are centered in them one by one, and a line break continues in the next row of boxes. If the text does not fit, it is treated as overflow.
- **Filling in forms from a roster (`layout/batch.py`)**: for each row, the text of the writing regions is replaced and `compose_document` is called once. The seed increases with the number of the copy, so that the same text is written differently in each.
  Pages without strokes are not output. The result is an ordinary multi-page layout, so changing paper, resuming from a checkpoint and the writing history need no separate state. `template_pages` records which page of the template each page corresponds to,
  and the canvas uses it to choose the background, page rules and writing regions.
- **Multiple pens (`ink`)**: as the last step of layout, `layout/pen_assign.py` fills in `pen` for each stroke. It is an index into `ink.pens` and does not affect stroke coordinates.
  Writing regions, ruled lines, headings, captions, formulas (including inline ones), charts, table lines and body text are matched in this order, and the first match applies. A pen set for a region takes precedence over other rules within it.
- **Signatures and drawings**: `core/drawings.py` stores them. The drawing pad and SVG import (`layout/svg_import.py`) produce the same kind of polylines. A writing region with a `drawing_id` writes the drawing instead of text:
  it is scaled proportionally to the region, follows the alignment and gets no random variation. The drawing's identifier is derived from its strokes and its content never changes, so the layout cache needs no separate invalidation.
  If the drawing has been deleted, layout returns 422 `DRAWING_NOT_FOUND` rather than leaving a gap and writing the rest, and jobs in the history that used it cannot be written again. When filling in from a roster, a column cannot be assigned to such a region.
  Only the lines of an SVG are used: filled shapes are written as outlines and text must first be converted to paths, with a notice for both. Hidden elements and white backgrounds are not written, and external references are not read.
- **Emphasis (`emphasis`, `layout/marks.py`)**: bold offsets each stroke at right angles to its direction and writes it 2–4 times, without changing the size or position of the character.
  In horizontal writing, underlines and emphasis dots are below the characters. In vertical writing, underlines are on the left and emphasis dots on the right. Underlines are also drawn under spaces, so they can serve as lines to fill in. Punctuation gets no emphasis dots.
- **Pinyin (`pinyin`)**: see “Pinyin annotations” below.

Layouts are cached by a hash of document + font + configuration and stored in `data/layouts/<id>/`. The `f32` paths read by the frontend are consecutive little-endian
`Float32` triples `(x, y, flag)`: `flag` 0 means travel to this point, 1 means write, and 2 means the last point of a stroke.

`core/layout_cleanup.py` cleans up old layouts, once 1 minute after startup and then every 15 minutes. The button in 「设置 → 备份」 (Settings → Backup) runs the same code with the same rules, and also works when automatic cleanup is off.
A layout is cleaned up only if all of the following are true. When in doubt, it is kept:

- It is not among the 50 used most recently and has not been used in the last hour. Reading, previewing, exporting, sending to the workbench and starting a job all count as use, recorded in `layouts.last_used_at`.
- It is not in the writing queue.
- No job in the `jobs` table uses it. The writing history and jobs that are running, paused, waiting for a pen change or resumable are all in this table.
- It is not the layout that an AI assistant just sent to the workbench and that is waiting to be opened.
- The document, font and settings still exist, so it can be laid out again. The content of a copybook is not saved elsewhere, so copybooks are always kept. For layouts filled in from a roster, the roster exists only in the layout, so they are always kept too. A layout is also kept if its row contains something this version does not know.

Cleanup first checks the rules again in one SQL statement and marks the layout `files_state = 'removing'`. From then on it is not served to any request, and the API returns 410 `LAYOUT_CLEANED`. The files are then deleted one by one by fixed names,
without listing directories, following links or touching other files. When all are deleted, the layout is marked `removed`. If the power fails or a file cannot be deleted, cleanup continues next time. The row and the settings used are kept.
Of the checkpoint records, only old ones superseded by a newer checkpoint of the same job are deleted. Nothing is cleaned up while writing. The switch is stored in `storage_settings.json`, and counts as off if it cannot be read.
When you add a new kind of layout file, also add it to `layout_files`. When you add a new place that refers to layouts, call `use_layout` before reading.

### Vertical writing and letter paper

Vertical pages are planned in `layout/compose/vertical.py`; character direction, column breaks and ruled lines are in `layout/vertical_text.py`. It shares the `compose_document` entry point with horizontal writing,
and preview, G-code, resuming from a checkpoint and page-by-page writing use the same result. Old documents, presets and jobs do not have this field and are treated as horizontal.

- **Columns and pages**: each column runs from top to bottom and columns run from right to left. A new page starts again at the rightmost column. Line spacing is column spacing, and 「每页行数」 (Lines per page) and 「每行字数」 (Characters per line) mean columns per page and characters per column. First-line indent, headings, alignment and paragraph spacing apply along the column.
- **Punctuation**: ，。、 and similar marks are written in the top-right corner of the character box. Brackets, book title marks, dashes and ellipses are rotated by 90°, and curly quotes become corner brackets. Line-breaking rules apply to columns, and dashes and ellipses are not split.
- **English and digits**: numbers with 1–2 digits are written upright in one box. Longer numbers and English are rotated 90° clockwise.
- **Formulas**: inline and display formulas are rotated 90° clockwise with the column and reduced if they are longer than it. Display formulas may be wider than one column and then cross the column rules.
- **Tables, charts and pictures**: these stay horizontal and are placed at the top of the page, with the following columns starting below them. They are reduced if too large and moved to the next page if they do not fit.
- **Writing regions**: body text regions are vertical; regions filled in separately remain horizontal.
- **Letter paper**: uses `ruled` (`style`, `pitch_mm`, `draw`). In vertical writing the rules are vertical and text goes between them; in horizontal writing they are horizontal lines. By default the rules are shown only in the preview, and the machine draws them only when `draw` is on.
  Preview rules are calculated by `canvas/verticalRules.ts` in the frontend, which must follow the same rules as `vertical_text.column_rule_segments`. The built-in presets are `letter_vertical` and `letter_horizontal`.

### Pinyin annotations

`layout/pinyin.py` adds pinyin above Chinese characters in horizontal reflow. It is off by default. When `mode` is `marked`, only characters with a specified reading in the document are annotated; when it is `all`, all Chinese characters are.

- **Scope**: headings, body text, lists and captions. Vertical writing, overlay, tables, formulas and separately filled writing regions are not annotated.
- **Readings**: `pypinyin` (MIT license) decides from the surrounding words and may be wrong. 「核对读音」 (Check readings) highlights characters with two or more common readings. Readings you specify are written to the document and take precedence. “一” and “不” get their original tones; tone changes are not handled.
- **Glyphs**: letters come from the current writer's font, and tone marks are drawn separately in proportion to the letters, so the font does not need letters with tone marks. If a syllable is wider than its character, the character spacing is increased; if it still does not fit, the letters are narrowed.
- **Line height**: lines with pinyin are made taller by the height of the pinyin. When the text size follows from 「每页行数」 (Lines per page), space for pinyin is reserved first. The frontend has a copy of this rule (`effectiveAutoFontRatio`), and both must be changed together.
- **Four-line guides**: their lines are classified as ruled lines, so with multiple pens they use the pen for ruled lines.

## 5. G-code and path optimization

Unnecessary points are first removed with the RDP algorithm. Strokes are then arranged according to `optimize.travel`:

| Value | Behavior |
| --- | --- |
| `min_time` (default) | Sorts all strokes together by acceleration and pen movement times, may write backwards, and joins adjacent end points. **The written shapes do not change, but the actual writing does not follow the stroke order** |
| `greedy_2opt` | Keeps the stroke order and direction of text and formulas, and optimizes only reversible strokes such as table lines and charts |
| `none` | Keeps the layout order |

With multiple pens, strokes are first grouped by pen and then arranged within each group, and end points are not joined across pens. Odd pages (numbered from 0) use the pens in reverse order, to reduce pen changes between pages.
`CompiledGcode.pen_runs` records the first stroke and last line of each pen. Commands that move to the pen-change position belong to the previous pen. Downloaded G-code has `M0` and a comment at each pen change;
the workbench does not send `M0` when writing. The estimated time includes moving to and from the pen-change position, but not the time it takes to change the pen by hand.

Strokes come out of layout in reading order; for vertical writing that is top to bottom and right to left. `min_time` breaks this order, so the two letter paper presets use `greedy_2opt`.

### Nib offset

`pen_offsets_mm` in the machine profile stores, by `pen_id`, how far to the right and down each pen writes from where it should, all measured relative to the same pen. Compensation is added to that pen's machine coordinates when G-code is compiled
(`nib_shifts` in `gcode/pens.py`); layout and preview are unchanged. The offset is converted with the machine's axis directions and mirroring but does not rotate with the page. The pen-change and paper-change positions are not compensated.

The compensation is the difference between the offset of each pen and that of the pen used to set the zero point. The program does not know which pen was mounted then, so by convention it is the first pen the job uses, and the interface says so. When resuming, it is the pen at the checkpoint.
If the same zero point is used for the next job, the pen from the previous job still applies (`zero_pen_id` in the controller). It is determined again as soon as the zero point or alignment changes. When changing this, make sure that 「移至断点」 (Move to checkpoint) and resuming use the same pen.

### Brush effect

`pen.brush` applies only to stepper Z. `gcode/brush.py` calculates a Z for each point: raised at the start and end of a stroke, pressed deeper at turns, with linear transitions between.

- Only text and formulas are processed; table lines, charts and ruled lines stay at one height. Dots shorter than 1 mm are not processed, and the transition of short strokes is at most a third of their length.
- The lift is at most 40% of the pen's travel; the extra depth is at most 10% of the travel and at most 0.5 mm. Whether the pen is up or down is determined by which end Z is closer to, and raising the pen on an emergency stop depends on this, so do not relax these limits.
- Z does not change faster than `z_feed`; if it would, that short section is slowed down.
- `min_time` writes strokes backwards and joins strokes that touch. Reversed strokes have `StrokeItem.flipped`, and their start and end are swapped accordingly. There is no brush effect at joints, so the interface suggests `greedy_2opt`.
- On an emergency stop the pen may already be partly raised. The distance to raise it is reduced accordingly, but is never less than 60% of the travel, so that it does not hit the upper limit.

G-code uses millimeters, absolute coordinates and the XY plane (`G21 G90 G17 G94`). Each page starts by raising the pen and ends by moving to the paper-change position. Compilation is refused if coordinates are outside the work area.
The frame check follows the bounding rectangle of the content at 70% of the travel speed and finally returns to the zero point. Coordinates are converted only in `inkcraft.machine.geometry`;
for the rules, see [Feature map: Coordinate conventions](FEATURES.md#3-coordinate-conventions).

## 6. GRBL control

### Flow control and state

- Character-counting flow control is used by default: characters in flight are counted against a 128-byte receive buffer with 8 bytes reserved. With `stream_mode = line`, each line waits for `ok`.
- Real-time commands (pause, emergency stop, cancel jogging, status query) use a separate priority queue and do not wait behind ordinary commands.
- Console commands, macros and custom start and end code may leave relative coordinates or inches on. Always send `G21` and `G90` before any coordinates. To raise the pen outside a page being written, use `manual_pen_up_commands`, which includes both.
- All values of the job state and machine state are in `JobState` and `MachineState` in `backend/inkcraft/api/schemas.py`.

### Pause, emergency stop and checkpoints

- **Pause**: sends `!`, waits until the machine has stopped completely, soft-resets to clear the buffer, restores the work coordinates and raises the pen. Resuming goes back to the start of that stroke.
- **Emergency stop**: sends `0x18` immediately without waiting for any lock. When the firmware's restart message arrives, stepper Z retracts in the raising direction; if it does not arrive, the machine enters the error state. Emergency stop requests use a separate thread and do not queue with other requests, and repeated emergency stops in progress are merged. Ordinary commands must first confirm within `_state_lock` that there is no emergency stop before they go to the serial port, so that no command slips out after the reset. After an emergency stop no more motion commands are sent, and the console allows only `$` queries until unlocked. The machine must then be unlocked and zeroed again.
- **Limit alarm**: after `ALARM:1` (hard limit) and `ALARM:2` (soft limit), GRBL responds only to a soft reset, so `0x18` is sent before unlocking and homing. This clears the zero point.
- **Controller restart**: a startup message not caused by a reset is treated as a restart: the job is marked as failed, a checkpoint is saved and the machine enters the alarm state. Machine coordinates return to zero after a restart, so stepper Z restores the Z zero point from the pen height before the restart, then raises the pen. Without a startup message, the job is also stopped if there are unacknowledged commands while the machine is idle or has not responded for more than 30 seconds.
- **Checkpoint**: calculated from the actual position of the nib, not from the commands sent, so a few strokes may be written twice rather than left out. It is saved every 20 strokes or 1 second, and immediately on an emergency stop, alarm, abort or disconnection.
- **Z zero point**: a soft reset clears G92. After a reset, stepper Z machines restore the Z zero point first and then raise the pen.
- **Connection**: reconnecting is refused while there is a job (409). Before disconnecting, the machine is stopped and the pen raised.
- **Resuming**: creates a new job and never zeroes automatically, even if 「开始时自动置零」 (Zero automatically at start) is on in the profile.
- **Double-sided**: `page_indices` of a job is the writing order. For double-sided writing it is all odd pages followed by all even pages, both ascending (`grbl/duplex.py`). The fronts are stacked in order,
  and turning the whole stack over reverses it, so that sheet 1 is on top again; the backs are therefore ascending too. Progress, checkpoints, resuming and pen changes depend only on this order and need no special handling for double-sided writing.
  Layouts with multiple pens reverse the pen order on every even page, which saves pen changes when pages are written in numerical order. Double-sided writing does not change the layout, so it needs a few more pen changes.
  A two-point alignment is valid only for the side it was measured on, and a job cannot be realigned partway through, so double-sided jobs are refused while an alignment is in effect (409 `DUPLEX_WITH_ALIGNMENT`).
  Roster layouts skip empty pages, so odd and even page numbers do not always match the front and back of a sheet. Jobs in which the two sides of a sheet belong to different copies are therefore refused as well (409 `DUPLEX_WITH_BATCH`).
- **Automatic pen change**: commands are sent only up to the last line of the current pen. When the machine has finished and stopped, a checkpoint is saved first, then the job enters `PEN_CHANGE` and `pen_change_ready` is pushed. The next pen's content is sent only after the user confirms.
  `ActiveJobContext.loaded_pen` records which pen is mounted. It changes only when a job starts, a pen change is confirmed or a paper change is confirmed. If resuming, or choosing another starting stroke, needs a different pen from the one mounted, a pen change comes first.
  If the first pen of the next page is different, changing the paper and the pen are combined into one prompt. If the job is paused on the way to the pen-change position, resuming writes the last stroke of the previous pen again.
- **Writing only a selection**: the job has a `selection`, the numbers of the strokes to write on this page, in the order of the `f32` path read by the canvas (strokes with fewer than two points are not counted). Only one page can be written at a time.
  Before compilation, `select_strokes` removes the other strokes, so progress, checkpoints and stroke numbers for resuming all count within the selection. `selection` is stored in the `jobs` table, and the same one must be used for reading the checkpoint, resuming and moving to the checkpoint,
  or the numbers will not match. The strokes have to line up with what is already on the paper, so if the zero point is valid, it is not set again even if 「开始时自动置零」 (Zero automatically at start) is on in the profile.

### Writing queue

- The queue is stored in the `write_queue` table and its rules are in `core/write_queue.py`. Each document is a separate job, so checkpoints, resuming and history need no special handling.
  The state of each entry is derived from its job and not stored separately. If an entry was interrupted and then resumed to the end, the last job is found through `recovered_from`, and the entry counts as finished.
- `POST /queue/{id}/start` starts the next entry only after the user confirms that the paper has been changed, and accepts only the first waiting entry. The program never goes on by itself.
- Once the queue has started, the next entry uses the existing zero point: the nib is parked at the paper-change position, not at the paper corner, so it must not be used for automatic zeroing. While more documents are waiting, the machine does not sleep after finishing one, because the motors would be released and the zero point would no longer be accurate.
- What is added is the layout at that moment, so changing the document later does not affect it. Layouts used by the queue are not cleaned up automatically.
- While a document from the queue is being written, the canvas shows its layout. When the job ends, it goes back to what the user had open.

### Job records and writing again

- The `jobs` table records the document name and font name when a job starts, so the history can still show them after the document or font has been deleted. A job created by resuming points to the original job with `recovered_from`.
- New columns are added to old databases at startup by `_ADDED_COLUMNS` in `core/db.py`. They are empty in old records; the interface shows 「未记录」 (Not recorded) and does not guess.
- If a record still says that it is being written but no such job is active, it is treated as interrupted by a program exit or power failure.
- Writing again loads **the layout stored at that time** and does not lay the document out again. If the layout data, the original document or any of the fonts used is missing, writing again is refused and nothing is substituted. For a job created by resuming, all pages of the original job are loaded.
- Writing again only reads data. It creates no job and does not change checkpoints. The interface does not allow it while a job is active.

For the steps, see [Connecting and controlling the machine](machine_control.md#7-safe-operation).

### MockGrbl

The simulator simulates the receive buffer, planner queue, movement times, alarms and resets. It can also simulate reports in inches and text errors. It runs at 10 times normal speed by default, which can be changed with
`--mock-speed`. The tests and 「GRBL 仿真模式」 (GRBL simulation mode) in the interface use the same implementation.

## 7. Interfaces

- **REST**: errors always have the form `{"error": {"code", "message", "details"}}`. Parsing, layout and font building return a task identifier, and progress is pushed over WebSocket.
- **Readings**: `GET /documents/{id}/pinyin` lists the position, reading and possible readings of each character. `PATCH` sets or resets the reading of one character and must include the character now at that position; if it does not match the document, 409 `DOCUMENT_CHANGED` is returned.
- **WebSocket**: the outer layer of every message is `{v, type, seq, ts, data}`.

  | Direction | Messages |
  | --- | --- |
  | Server → frontend | `machine.status`, `job.progress`, `job.event`, `task.progress`, `writer.changed`, `layout.handoff`, `queue.changed`, `update.status`, `phone.status`, `phone.action`, `alarm`, `serial.log` (needs a subscription), `pong` |
  | Frontend → server | `ping`, `subscribe`, `jog`, `jog.cancel`, `estop` |

- **Keeping types in step**: REST types are generated from `docs/openapi.json`. WebSocket types are maintained by hand in `frontend/src/api/domain/machine.ts`.
- **Writing reminders**: `attention` in `machine.status` is something waiting for a person (changing paper, turning the stack over, changing pens, finished, fault). Its `id` is new each time, and it becomes `null` when the cause is gone.
  The frontend uses the `id` to avoid duplicates and records it in the browser, so refreshing, reconnecting and having several tabs do not repeat a reminder, and events during a disconnection are caught up on afterwards. Emergency stops and aborts produce no `attention`.
- **Origin check**: write operations and WebSocket connections started by other websites are rejected. To allow access from another address, add its origin with `INKCRAFT_ALLOWED_ORIGINS`. An unregistered public domain as Host always gets 403 (to prevent DNS rebinding); IP addresses, single-label host names and local network suffixes are allowed.
- **Updates**: the running service only checks and downloads. The start script replaces files before the service starts, so jobs are not interrupted. A file lock makes sure that only one installation runs at a time in a directory. The service exits with code 75 to request “install, then restart”.
  Version information and SHA-256 come only from `api.github.com`; the website and mirrors only transfer the package. Two settings decide the download line: `download_source` (website, GitHub) and `download_mirror` (for GitHub only). In automatic mode, a small part is fetched from each line to measure its speed, they are tried from fastest to slowest, and the next line continues where the last one broke off; a line chosen by hand is the only one used. The list of mirrors is maintained on the website, and `update/lines.json` is the built-in copy. `update/lines.py` is shared with other projects, so do not change it here. The website only has stable releases of the official repository. `bundle.json` in the portable package records the version and the checksum of each file, and is used to keep
  files the user changed in `config/` and `fonts/` and to delete old files. Source installations do not have this manifest and only announce new versions. The update routes accept only requests from this computer.
- **MCP**: tools are implemented through the REST API and do not touch the controller directly. There is no tool to start writing or move the machine; see [Connecting an AI assistant](mcp.md).
- **AI writing**: `inkcraft.ai_writing` only sends and receives text. It does not import the controller and gives the model no tools. Its routes accept only requests from this computer and are not offered over MCP.
  `POST /ai/generate` returns one JSON object per line, and the last line is always `done` or `error`. If the browser disconnects, the upstream request is canceled immediately. Anything that looks like a key is hidden from upstream errors before they are shown,
  and the log records only the result and the time taken. When request validation fails, every route returns only the location of the field and the reason, not the submitted content. For usage, see [AI writing](ai_writing.md).
- **Phone view**: `inkcraft.phone` is a separate ASGI application. When turned on, it listens on the local network in its own thread, event loop and port (the first free port from the workbench port plus 1). The workbench API is not opened up with it.
  It has only four requests: pair, status, pause and emergency stop. Reassess the risks before adding any request that makes the machine move. The pairing code has 144 bits, is valid for 3 minutes and can be used once. The token it is exchanged for is kept only in memory as a SHA-256 hash
  and expires after 12 hours without use. Only private source addresses are accepted, and `Host` must be an IP address (to prevent DNS rebinding). The emergency stop uses the separate thread of `ctx.estop()`.
  The phone page needs no build step and fetches the status every second. If it gets none for more than 5 seconds, it says that the progress is out of date. The emergency stop button can always be pressed, and the page says clearly if it was not delivered. The `/phone` management routes accept only requests from this computer. For usage, see [Phone view](phone.md).

## 8. Runtime data

Everything is in `data/` (which can be changed with `--data-dir`) and is not under version control.

| Path | Contents |
| --- | --- |
| `app.db` | Machine profiles, documents, layouts, jobs, checkpoints, background tasks |
| `documents/`, `layouts/` | Imported files, parsing results and document history; layouts |
| `presets/` | The user's page style presets |
| `backgrounds/` | Uploaded background images, and the text positions taken from PDF backgrounds |
| `font_builder/priors/` | Downloaded standard stroke-order data |
| `font_builder/builds/` | Scans and intermediate results of fonts built in the workbench |
| `font_builder/sheets/` | Collection sheets; supplement sheets also store `supplement.json` and the scans uploaded last |
| `font_builder/supplements/` | Records of written-in and generated characters, and backups of the font before them; the latest 5 backups are kept per writer |
| `font_builder/autofill/` | Previews of generated characters; the latest 3 are kept |
| `font_builder/handwriting/` | Progress of pen tablet entry, with one directory per session and one file per character; kept after the font has been created, so that you can continue |
| `drawings/` | Signatures and drawings, one file each; not included in settings backups |
| `storage_settings.json` | Whether old layouts are cleaned up automatically |
| `update_settings.json`, `update_lines.json` | Update settings, and the list of mirrors fetched from the website |
| `updates/` | The downloaded update waiting to be installed and the result of the last installation; always in `data/` in the program directory, regardless of `--data-dir` |
| `ai_settings.json`, `ai_key.json` | Provider settings and key for AI writing; the key is tied to the protocol and API address, and deleted as soon as the address changes |
| `cache/mineru/` | MinerU parsing cache |
| `logs/` | Logs, one file per day; the latest 14 are kept |

**Writing files**: files that are rewritten are written with `write_atomic` in `core/files.py`, which first writes a temporary file and then replaces the old one, so the old content stays complete if the power fails. After parsing in the background, save with `ctx.finish_import`,
so that a document deleted in the meantime does not come back.

**Document history** is in `versions/` in the directory of each document, and `core/document_history.py` reads and writes it:

- Each version is a complete, compressed `DocIR`. `index.json` records the order, the current version and which version each one was made from (where undo goes back to). Routes that change a document always save with `ctx.save_edit` and never directly with `save_docir`, or that change could not be undone separately.
- It is created on the first change, starting with the content before the change, so old documents can be undone too. If you undo and then make a change, the undone versions stay in the list.
- The version is written first, then the document, and the index last. If the program crashes in between, or an old version without history changed the document, the next operation records the existing content as 「未记录的修改」 (Unrecorded change).
- The latest 60 are all kept. Of the older ones, the last in each hour is kept, up to 200 in total. The original content is always kept. Picture files are not copied with versions, and editing a document never deletes them.
- You cannot undo, redo or restore a version while there are unapplied changes in Markdown mode, so that they are not lost. The undo shortcut for documents does not work in the canvas view, because you could not see the document change there.

A **settings backup** is a JSON file with a format identifier, format version and application version, read and written by `core/backup.py`:

- It contains machine profiles, the user's page style presets, and the personal templates, appearance and colors that exist only in the browser (which `utils/settingsBackup.ts` in the frontend sends with the request and writes back). When you add an interface preference worth taking along, add it to `PREFERENCES` in that file.
- The switch for cleaning up old layouts is on the server and has its own entry, `auto_clean_layouts`. Old backups do not have it, and importing them keeps the current setting.
- The serial port is exported as `auto`, and `previous_steps` (the steps written back to the firmware when a size calibration is undone) as empty; on import, both keep their local values. Update settings, panel state and “already seen” marks are not included. The key and settings for AI writing are neither exported nor accepted on import: someone else's backup must not be able to send your key to a different address.
- Import is refused if the format version is newer. Unknown fields are listed and ignored. Machine parameters go through the same model validation as manual editing.
- Import holds the controller's operation lock, so no jobs, movements or connections can start; the emergency stop does not wait for this lock. Preset files and the cleanup switch are replaced first and the database is committed last. If any step fails, everything is restored. If the power fails during the replacement, the preset files may be updated and the machine profiles not; just import again.

## 9. Workbench interface

The navigation on the left has two groups. Document, paper and handwriting are the main path for every piece of writing, and it leads directly to the machine panel. Forms and fine-tuning are optional steps, set apart by a divider. The canvas or document editor is in the middle, the machine panel on the right and the writing control bar at the bottom. When changing the interface, keep to the following:

- The emergency stop is always visible and clickable, above any dialog. The red and yellow color scheme is used only for the emergency stop.
- When the user clicks 「开始书写」 (Start writing), `utils/preflight.ts` checks every page to be written. Content outside the range prevents starting. Characters left blank and a missing zero point are listed first, and the user decides whether to deal with them or write anyway. If there are no problems, writing starts directly without an extra click.
  The confirmation is above the control bar and does not overlap 「开始书写」 (Start writing), so that a double click cannot skip it. If there is an unfinished job, setting the zero point there is not offered.
- When the control bar explains why writing cannot start, it also gives a way to deal with it. This only opens a panel and moves the focus; it does not connect or move the machine for the user.
- The current document, page number and page settings are stored in the browser (`stores/workspaceSession.ts`) and restored after a refresh or restart. They are not saved in demo mode. While writing, the job's layout takes precedence.
- While writing, pause, pen change and abort are on the left of the control bar and 「开始书写」 (Start writing) on the right, to avoid clicking the wrong one.
- All confirmations (including deleting documents and handwriting) use buttons in the page, not `window.confirm`, which would block the page and disable the emergency stop.
- Global shortcuts such as emergency stop and pause are in `hooks/useGlobalShortcuts` and do not depend on the canvas being shown.
- Collapsing the machine panel turns off keyboard movement. The panel opens automatically if there is a job to resume.
- The first-use guide is a line below the top bar, not a dialog. It handles no keys and is hidden while a real machine is writing. Steps are completed only by the real state (see `stores/useGuideStore`). The guide does not connect, disconnect or move the machine, and does not switch away from a connected real machine.
  Whether the user is new is determined first thing at startup: the browser has nothing stored by this program, and `GET /usage` shows that the server has no user data.
- Changes in Markdown mode that have not been applied are kept per document in `stores/useMarkdownDraftStore.ts`, in memory only. `base` records the content when the changes were begun, to tell whether the document was changed elsewhere.
- All changes to a document go through `saveEdit` in `stores/slices/documentSlice.ts`. They are saved one at a time, each based on what the previous one saved. If another document has been opened by the time a save finishes, the interface is not updated.
- The smallest text size is 12px.
- While waiting for a pen change, 「等待换笔」 (Waiting for pen change) is shown in place of 「暂停」 (Pause) and cannot be clicked. The change can be confirmed only in the pen-change dialog, so that an accidental click does not write with the wrong pen.
- Transitions and animations are all in `frontend/src/styles/motion.css`. They use only movement and opacity, and must not delay clicks, let alone affect the emergency stop. Canvas animations first check with `utils/motion.ts` whether the system asks for reduced motion.
- Data that changes every frame (preview progress, zoom, nib position) does not redraw the canvas through React: the engine keeps the still parts and draws only newly written strokes and moving parts.
- Colors are derived from three: the main color, the interface background and the canvas background. The rules are only in `frontend/src/theme/palette.ts`; `styles/tokens.css` holds only colors shared by all color schemes (machine state, emergency stop, warnings).
  Components and the canvas do not hard-code theme colors: CSS uses variables, the canvas uses `scene.colors`, and marks drawn on the paper use `accentOnPaper` (the paper stays light in dark mode).
- With any custom colors, the contrast of body text and text in the main color is at least 4.5:1. If the main color is close to the red of the emergency stop, its hue is moved away automatically. Check again after changing the rules.
- A selected state must not rely on the background color alone. It also needs an outline, bar or solid fill with a contrast of at least 3:1.
- Notifications do not disappear while the pointer or keyboard focus is on them.
- The shortcut list is maintained only in `utils/shortcuts.ts`. When it changes, update the shortcut tables in the [User guide](user_guide.md#10-keyboard-shortcuts).
- Diagnostic information gets pasted into public Issues, so it must not contain file names, paths, document contents, machine names or serial ports.
- Text written by a model is shown only as plain text, and the user decides whether to apply it. The key exists only in the input box of the settings dialog, never in a store or browser storage.
  The document can be edited while text is being generated. `utils/aiEdit.ts` checks the position again before applying, and does not replace anything if it no longer matches.

## 10. Building handwriting fonts

The pipeline is `segment → align → synthesize → qc → export`. The workbench and the command line share `hwbuilder.local_runner`.

### Training

1. Scans are straightened with the ArUco markers. The binary page bar code in the header determines which page of the collection sheets it is (the upload order is used only if it cannot be read). The grid lines are then filtered out and the characters cut out.
2. The characters are thinned to a skeleton and matched with the standard stroke order, to recover the order and direction of the strokes.
3. Habits of stroke position and shape are learned from the matches and applied to characters that were not written. At least 20 handwritten Chinese characters are needed.
4. Some of the handwritten characters are held out of training and used to report how much the error went down.

Training uses only the CPU. In tests with computer fonts in place of handwriting samples, the error on characters not used for training fell by 6%–13%, and the proportion of misplaced strokes from 25.6% to 7.6%. Real scans have not been tested yet.

With CUDA, SDT-LoRA fine-tuning can be tried as well (experimental). It has no pretrained weights, and is used only if it beats the standard stroke order on the held-out characters.
Notebook 03 for Colab uses the same criterion. `meta.model` in the font is set to `sdt-lora-r8` only if the glyphs were really generated by that model.

### Quality checks

| Check | Criterion |
| --- | --- |
| Range and number of points | Within `0..1000`; at most 120 points per stroke and 450 per character |
| Number of strokes | Ratio to the standard number of strokes between 0.65 and 1.20 |
| Difference between variants | Chamfer distance between variants of the same character of at least 18 |
| Legibility check | The character is among the top 3 candidates of the offline model; only GB2312 level 1 characters are checked, excluding 95 that the model does not reliably recognize even in standard form |

The legibility check needs the optional `ocr` dependency and is skipped if it is not installed. In tests with glyphs rendered from the standard stroke order, about 1% were rejected by mistake; 85%–88% of characters missing 35% of their strokes were caught,
and 93%–95% of characters with misplaced or distorted strokes. Each character takes 5–10 milliseconds. The 95 excluded characters were determined for the current model (PP-OCRv4) and must be determined again if the model changes.

### Writing in missing characters

This adds characters to an existing font without rebuilding it. Recognition and merging are in `hwbuilder/supplement.py`; records, backup and restore are in `inkcraft/writers/supplement.py`.

1. **Choosing characters**: `missing_glyphs` of the layout is deduplicated and sorted by frequency. Characters in formulas, tables and writing regions are included. Characters can be added and removed, and each is written 1–3 times.
   The `coverage` route is not used: it counts the original Markdown text, so formulas would be counted letter by letter as LaTeX source, and the text of writing regions would be missing.
2. **Matching pages**: if the sheets have several pages, the page bar code identifies each scan as soon as it is selected (`identify_scan_pages`). Unlike when building a whole font, unrecognized pages are not assumed to be in order;
   the user chooses the page. If there are several scans of the same page, the extra ones must be removed or corrected. The route only returns the recognition result, and merging uses the page numbers finally chosen in the interface.
3. **Recognition**: cutting, stroke matching, quality checks and the legibility check are shared with building a whole font. Pages without the four corner markers are not processed, so that characters are not mistaken for others. Chinese characters are scaled to the usual size of Chinese characters in the font,
   while punctuation, digits and letters are placed with the size and position of printed type.
4. **Variants**: whether a character can be added depends only on the handwritten strokes. If there are fewer variants than the font has on average, natural variations of the handwritten strokes are added.
5. **Merging**: the original font is copied and only new glyphs are added. Every existing glyph, variant and kerning row is checked to be unchanged, and the result must pass `verify()` before it replaces the original file. Existing characters are not overwritten, except that automatically generated characters are replaced by handwritten ones. If no character passes, the font is not changed.
   Layouts being read continue with the old content. Jobs being written use the saved layout and are not affected.
6. **Restoring**: the original file is backed up before it is replaced, and you can restore step by step from the latest. If the font was changed in another way after the characters were added, restoring is not offered, so that those changes are not lost.
7. **Demo fonts**: these are not modified. The characters go to a copy named 「原名（补写）」 (original name, supplemented), and later ones are added to the same copy. Undoing the first addition deletes the copy.

The key of the layout cache contains the font's `content_sha256`, so the cache is invalidated automatically after adding or restoring. The server pushes `writer.changed` (`content_changed: true`), and the workbench lays the document out again, or waits until writing has finished.

### Pen tablet entry

No printing or scanning: characters are written one by one on the page, and the order and direction of strokes are those of the person writing. Processing is in `hwbuilder/handwriting.py`, progress in `inkcraft/writers/handwriting.py`, and the interface in `components/studio/handwriting/`.

1. **Capture**: `components/common/InkPad.tsx` receives a stylus, pen tablet, finger or mouse through pointer events and recovers the intermediate points that the browser merged. Once a stylus has been used, fingers are no longer accepted, so a palm resting on the screen leaves no strokes.
   Points are first resampled at equal distances and then smoothed, so corners are not rounded off even when writing fast with few points. Pressure is not recorded.
2. **Saving**: each character is saved as soon as it is written. If saving fails, it stays in the page and is retried at the next save. Each character immediately goes through the quality and legibility checks. If there is doubt, a notice is shown, but you can go on writing.
3. **Size and position**: Chinese characters keep their size in the collection box. When added to an existing font, they are scaled to the usual size of its Chinese characters. Punctuation, letters and digits are placed relative to the baseline on the drawing pad.
4. **Writing to the font**: a new font is created, or the characters are merged into an existing one in the same way as written-in characters, with the same backup, restore, added variants and handling of demo fonts. Characters already in the font cannot be written again; adjust the glyph instead.
5. **Continuing**: you can create the font and use it, then write more characters and add them. If the font was deleted, it is generated again from the characters already written.

By default the service listens only on this computer. A pen tablet or pen display connected to the computer can be used directly. Writing on a separate tablet requires opening the service to the local network with `--host`, and because the API has no login, do this only on a network you trust.

### Generating characters automatically

Missing characters are derived from those already in the font, without handwriting. Generation is in `hwbuilder/autofill.py` and previews in `inkcraft/writers/autofill.py`. Writing to the font, backup, restore and the handling of demo fonts are the same as for written-in characters.

1. **Learning**: the Chinese characters in the font are paired stroke by stroke with the standard stroke order and given to the `WriterStyleModel` used for building whole fonts. Glyphs from scans and manual adjustment are preferred. If there are fewer than 20, other glyphs are used and the preview says so.
   Automatically generated characters are never used for learning, so that errors do not accumulate. Characters whose number or order of strokes does not match the standard are left out.
2. **Evaluation**: cross-validation compares the error of the learned handwriting and of the standard stroke order on characters not used for learning. If there are fewer than 20 usable characters or there is no improvement, the result is just the standard stroke order with natural variation. The preview says so, and the user decides.
3. **Scope**: only Chinese characters with a standard stroke order are generated. Punctuation, letters and digits have no reliable template. They are listed together with characters that have no standard stroke order, and can be written in by hand.
4. **Size and position**: estimated from the size and center of the font's Chinese characters relative to the standard glyphs. Generated characters must pass the quality and legibility checks, and the result is reported for each one.
5. **Writing to the font**: the preview exists only in `data/` and is written to the font after confirmation. If the font has changed since the preview, a new preview is required.

Results of tests with font glyphs in place of handwriting samples (system fonts rendered as bitmaps and recognized like scans, with a character box of 1000, comparing the mean point error on characters not used for learning):

| Font | Characters learned from | Standard stroke order | Generated characters |
| --- | --- | --- | --- |
| 楷体 (KaiTi) | 100 | 41.2 | 38.9 |
| 华文行楷 (STXingkai) | 100 | 77.8 | 74.6 |
| 华文行楷 (STXingkai) | 200 | 75.4 | 73.4 |
| 方正舒体 (FZShuTi) | 30 | 84.1 | 80.4 |
| 方正舒体 (FZShuTi) | 100 | 85.2 | 75.2 |

The improvement is small. What is learned are habits of stroke position, length and curvature, not joined or omitted strokes or special ways of writing components. In a semi-cursive font, generated characters look neater than the original ones.

### Adjusting single glyphs

Reading and writing are in `hwfont_sdk/edits.py`, the routes in `api/routes/glyph_editor.py` and the interface in `components/studio/glyph-editor/`.

1. **Saving**: the font is copied and only one variant is updated, with its source recorded as `manual`. All other glyphs, variants, kerning and additional data are checked row by row to be unchanged, and the file is then replaced as for written-in characters.
   Coordinates must be integers in `0..1000`, with 2 to 120 points per stroke, and at most 64 strokes and 450 points per character. Characters that already exceeded these limits may stay as they are. If the legibility check does not recognize the character, a notice is shown, but saving is not prevented.
2. **Restoring**: however many times a variant was changed, restoring returns to the row before the first change, identical point by point.
3. **Simultaneous changes**: each variant has a content identifier, `revision`, and saving includes the value from when it was opened. If it does not match, `GLYPH_CONFLICT` is returned, and the user chooses whether to load the other version or overwrite it.
4. **Relation to restoring the whole font**: when an addition of characters is undone, adjustments to other characters are carried over to the restored font. If characters to be removed with it were adjusted, they are listed first and the font is restored only after confirmation.
   Adjustments do not count when checking whether the font was changed after the addition, so it can still be undone after adjusting glyphs.
5. **Demo fonts**: cannot be changed directly. The copy is the same one used for written-in characters.
6. **Editing**: when nearby points are moved along, the effect fades smoothly with the distance along the stroke and only affects that stroke. Strokes that are not selected do not change at all. Moving and scaling stop at the edge of the character box and do not flatten the glyph.
   Keys work only while the editor is open and do not move the machine. While writing, running a frame check or jogging, `Esc` is still the emergency stop.

A character selected on the canvas cannot be opened for adjustment directly: strokes on the canvas record only their paragraph and points, not which character or variant they belong to.

### Copybooks

`inkcraft/layout/copybook.py` first decides which character goes into each box. The PDF for printing and the page for the machine are both drawn from this plan, so if the grid is printed first and the machine then writes the models, the positions match.

- **「逐字练习」 (Character by character)**: one line per character, with the model, a few characters to trace and empty boxes. Repeated characters, punctuation and spaces are left out. **「通篇临摹」 (Copy the full text)**: the original text box by box, with each paragraph on a new line and optionally every other line empty.
- **Model characters**: the variant with the highest quality in the font, drawn as vectors from the stroke polylines. Chinese characters are centered in the box, letters and digits only horizontally, and punctuation keeps its position in the character box. Characters not in the font are left blank and listed; no other font is substituted.
- **Machine**: the model characters are stored as an ordinary layout (with `doc_id` `__copybook__`). Frame check, writing and resuming use the existing process, and the layout core was not changed.
  A pen has only one ink color, so characters for tracing are not written. The box borders can be written as well; the dashed lines of the 田字格 and 米字格 grids are not.
- In the writing history it appears as 「字帖」 (Copybook). It can be written again with the same page and does not depend on a document.
- Copybook settings are not saved; every request contains all of them. While the canvas shows a copybook, changing the document or layout settings goes back to the document.

## 11. Not yet verified, and known limitations

- Control has been tested automatically only on MockGrbl. Recent changes such as the emergency stop and resuming from a checkpoint have not yet been verified on a real machine.
- Peak video memory on a GPU, the deviation at the four corners in overlay mode, and training and legibility with real handwriting scans have not been measured.
- Detecting the blanks in a form has been tested only with forms we made ourselves and simulated scans (tilt, uneven light, noise, JPEG compression), not with real forms or phone photos.
- Writing in missing characters has been tested only with synthetic scans, not with real handwriting scans.
- Pen tablet entry and drawing signatures have been tested only with a stylus simulated in the browser and a mouse, not with a real pen tablet, stylus or tablet. The resulting fonts and drawings have not been written on a real machine either.
- Photo import has been tested only with synthetic photos and handwriting exported by this program. The recognition rate for real photos and real handwriting has not been verified.
- Automatically generated characters have been evaluated only with font glyphs, not with a real handwriting font, and have not been written on a real machine.
- Adjusting single glyphs has been tested only in the browser and on the simulator. Touch operation has only been simulated in the browser.
- Copybooks have been written only on the simulator. Whether model characters written by the machine line up with a printed grid has not been verified on a real machine.
- The position accuracy after changing pens and nib offset compensation have not been verified on a real machine. Check the position yourself after changing pens.
- The Z coordinates and speeds of the brush effect have been checked only on MockGrbl. It has not been written with a soft-tip pen on a real machine. The canvas preview does not show line thickness. All pens of a job share one set of brush settings.
- There are 49 snapshot regression cases for formulas and 16 for charts. Charts traced from bitmaps have none.
- Writing only a selection and the writing queue have been run only on MockGrbl. Whether the added strokes line up with the existing writing on paper has not been verified on a real machine.
- Vertical writing and letter paper have been written only on MockGrbl, not on a real machine.
- The effect of bold depends on the width of the nib and the paper, and whether small pinyin letters are clear depends on the width of the nib. Neither has been verified on a real machine.
- Phone view has been tested only with a phone simulated in the browser and MockGrbl, not with a real phone, the Windows firewall or a real machine.

## 12. Features waiting for verification on a real machine

The following features are implemented and have been tested on the simulator. They count as complete only after they have been verified on a real machine. Once verified, remove them from the table and add them to the changelog.

| Feature | What needs to be verified | Steps |
| --- | --- | --- |
| Size calibration and pen-down test | The actual length after writing the steps, and the pressure and speed of the test grid | [Calibration](machine_control.md#5-calibration) |
| Paper alignment | Whether text falls inside the boxes when the paper is crooked | [Paper alignment](machine_control.md#6-paper-alignment) |
| Double-sided writing | Whether the front and back are in the same position after turning the paper over | [Double-sided writing](machine_control.md#double-sided-writing) |
| Nib offset compensation | Whether different colors line up after changing pens | [Nib offset](machine_control.md#nib-offset) |
| Brush effect | The variation in thickness with a soft-tip pen, and whether raising the pen on an emergency stop hits the upper limit | [Brush effect](machine_control.md#brush-effect) |
| Phone view | The response of the emergency stop on a phone, with a real phone and the Windows firewall | [Phone view](phone.md) |

There are currently no features that have been decided on but not implemented.

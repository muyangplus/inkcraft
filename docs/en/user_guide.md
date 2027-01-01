# User guide

English | [简体中文](../user_guide.md)

This document describes the workbench features in the order you use them when writing something. To install and start InkCraft, see [Installation and startup](getting_started.md). For wiring, calibration and safe operation of the machine, see
[Connecting and controlling the machine](machine_control.md).

## 1. The workbench

| Position | Contents |
| --- | --- |
| Left navigation | 「文稿」 (Document), 「纸张」 (Paper) and 「笔迹」 (Handwriting) are the main path for every piece of writing; use 「填表」 (Forms) and 「精调」 (Fine-tuning) when you need them; 「历史」 (History), 「日志」 (Log) and 「设置」 (Settings) are below |
| Middle | The canvas preview or the document editor, or both side by side |
| Right | The 「写字机」 (Machine) panel: connecting, setting the zero point, moving, calibration and alignment; it can be collapsed |
| Bottom | The writing control bar: stroke preview, frame check, start writing, pause and abort |

The emergency stop button is always visible. While the machine is moving, pressing `Esc` is also an emergency stop.

After you refresh the page or restart, the previous document, page number and page settings are restored.

## 2. Documents

### Importing

Drag a file onto the canvas, or click import in 「文稿」 (Document). `.docx`, `.pdf`, `.txt` and `.md` are supported, up to 100 MB per file. The encoding of text files is detected automatically from UTF-8, UTF-16 and GBK.
You can also click 「输入文字」 (Type text) and write directly.

Body text, LaTeX formulas, tables, and bar, line, pie and scatter charts are converted to single-line strokes. Unsupported formula commands are written out as they are, so check the canvas before writing.

### Splitting and cropping on import

After you choose a file, a preview window opens first. You can import the whole file at once or split it into several documents:

- **「直接导入全文」 (Import everything)**: imports the file right away without splitting it.
- **Splitting**: when several chapters or experiments are found, they are listed as separate documents. You can rename, merge or delete them, or divide one in two with 「从当前页拆分」 (Split at this page). Tick page thumbnails to change which pages belong to each document; hold `Shift` to select a range.
- **Cropping (PDF only)**: drag a box on the preview so that only the content inside it is parsed. The box can be applied to the pages of this document or to all pages.
- **Headers and footers**: tick 「自动排除页眉页脚」 (Exclude headers and footers) to leave out headers and footers. In a PDF these are taken to be the top and bottom 8% of each page.

Then click 「开始解析导入」 (Parse and import).

### Importing photos

「拍照导入」 (Import from photos) recognizes the text in photos or scans (JPG, PNG, WebP, BMP or PDF, up to 40 at a time). You check the text against the photos, and then it becomes a document. Recognition runs on your own computer, and photos are neither uploaded nor saved.

- It needs the optional `ocr` component; see [Installation and startup](getting_started.md#2-installation). The Windows install script already includes it.
- Printed text works best. Handwriting, especially joined-up writing, produces more errors. Vertical text, columns, tables and formulas cannot be reproduced.
- Lines that the recognizer is unsure about are outlined on the photo. You can rotate a photo that is tilted or sideways and recognize it again.

### Editing

Switch to the split view or the document view to edit. There is a 「渲染模式」 (Rendered mode) and a 「Markdown 模式」 (Markdown mode). In rendered mode you can edit text directly and insert formulas, pictures and tables.
While editing text, add bold and underline with the buttons or `Ctrl+B` and `Ctrl+U`. Add emphasis dots with the button.

Changes in Markdown mode are written to the document only when you click 「应用 Markdown 并刷新画布」 (Apply Markdown and refresh the canvas) or press `Ctrl+S`. Until then they are kept when you switch to another document or close the editor, but lost when you refresh the page. If the document has been changed elsewhere in the meantime, a notice appears; applying then overwrites those changes.

Click 「导出 .md」 (Export .md) to save the current document as a Markdown file.

You can also draft and rewrite with your own model service; see [AI writing](ai_writing.md).

### Undo and earlier versions

Every change leaves a version. You can undo and redo in the editor. 「历史版本」 (Earlier versions) lists previous versions and shows which text restoring one would add and remove. Restoring can itself be undone.

The latest 60 versions are all kept. Of the older ones, one per hour is kept, up to 200 in total. Layout settings, overlay positions and writing regions are not included. Deleting a document also deletes its earlier versions.

## 3. Paper and layout

### The two layout modes

| Mode | Suitable for |
| --- | --- |
| 「智能重排」 (Reflow) | Laying the text out again on the paper you chose, with automatic punctuation rules at line starts and ends, alignment to ruled lines and page breaks |
| 「原稿套打」 (Overlay) | Writing at the positions of the original file, for forms or worksheets that are already printed. It is meant for PDF; save Word documents as PDF first |

In overlay mode you can shift, rotate and scale the whole page, or select one block and adjust it separately. If the paper is not straight, correct it with [paper alignment](machine_control.md#6-paper-alignment).

### Paper, text size and ruled lines

In 「纸张」 (Paper) you can set the size, margins, text size, line spacing and ruled lines. You can also apply a preset, or save the current settings as a personal template. To start over, click 「恢复默认」 (Restore defaults).

- **Vertical writing and letter paper**: you can switch to vertical writing, from top to bottom and right to left. There is a vertical and a horizontal letter paper preset. By default the ruled lines are shown only in the preview; you can choose to have the machine draw them.
- **Page rules**: the first page and later pages, or odd and even pages, can use different backgrounds, margins, line counts and handwriting. You can also set individual pages.
- **Background**: you can upload an image or a PDF as the page background. By default it is only for lining things up in the preview and is not written on paper.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/vertical-letter-dark.png">
  <img alt="Vertical letter paper: a short text set in columns from right to left, with the vertical letter preset selected on the left" src="../images/vertical-letter-light.png">
</picture>

### Emphasis

Underline, emphasis dots and bold are kept when you import Word and Markdown files. Bold writes each stroke several times with a small offset. The number of passes and the width are adjustable, and bold makes writing take longer. Each of the three can be turned off separately.

### Pinyin annotations

You can add pinyin above Chinese characters, either for chosen characters or for all of them, and optionally draw four-line pinyin guides. The reading of characters with several pronunciations is chosen from the surrounding words and may be wrong. Click 「核对读音」 (Check readings) to go through them one by one.

Pinyin is available only for horizontal reflow. Tables, formulas and separately filled writing regions are not annotated.

## 4. Handwriting

- **Writer**: each writer has one handwriting font. To make and extend fonts, see [Building a handwriting font](font_building.md).
- **Mixed handwriting**: when you tick two or more writers, each character uses the handwriting of one of them, chosen at random by weight.
- **Neatness**: controls both jitter and how much strokes are joined. Lower values are messier.
- **Missing characters**: by default, characters that the font does not have are left blank and marked with a red dashed box on the canvas. You can write them in, generate them automatically, or use the built-in single-line glyphs.
- **Multiple pens**: up to 6 pens. You can choose which pen is used for body text, headings, formulas, table lines and so on. Each page is written pen by pen. After one pen finishes, the machine stops and asks you to change pens.
  Differences in nib position can be compensated with [nib offset calibration](machine_control.md#nib-offset).

## 5. Forms

### Writing regions

Add a field in 「填表」 (Forms), or press `R` and drag a box on the canvas, to write text at a given position. Each region can have its own text size, alignment, handwriting and pages.

「每行格数」 (Boxes per row) and 「格子行数」 (Rows of boxes) write one character per box, centered in each box. This suits ID numbers and composition paper.

### Detecting the blanks in a form

1. Click 「选择空白表格…」 (Choose an empty form…) and choose a PDF (its first page is used) or an image. If the background is already a form, click 「识别当前底稿」 (Detect in the current background).
2. On the canvas or in the list, click the blanks you do not need to remove them.
3. Click 「生成 N 个书写区域」 (Create N writing regions).

For a PDF, regions are named after the text in the form. For an image, they are numbered in order. If the image of the form is crooked, straighten the sheet and scan it again.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/form-detect-dark.png">
  <img alt="Detecting the blanks in a form: the 6 blanks found are marked on an empty reading card and listed by name on the left" src="../images/form-detect-light.png">
</picture>

### Filling in forms from a roster

1. Prepare a roster as `.xlsx` or `.csv`. The first row holds the column names, and each row after it is one copy, up to 500 rows.
2. Create the writing regions first, then choose the roster file and pick a column for each region.
3. Click generate, and check for overflowing text, missing characters and empty cells as prompted. You can preview each copy.

After each sheet, the machine stops for you to change the paper and shows which roster row comes next. If interrupted, writing continues from that copy. The roster file is read only on your computer and is not saved, so you need to choose it again after refreshing the page.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/form-batch-dark.png">
  <img alt="Filling in forms from a roster: the 5 copies are listed on the left, and the canvas previews the first reading card" src="../images/form-batch-light.png">
</picture>

### Signatures and drawings

Draw a signature by hand, or import SVG line art (up to 5 MB). It is saved so that you can place it on any document as often as you like, and drag and scale it.
Only the lines of an SVG are written: filled shapes are written as outlines, and text must first be converted to paths.

## 6. Fine-tuning

- **Jitter details**: random variation of character size, slant, baseline and spacing, and how variants of the same character are chosen.
- **Formulas, pictures and tables**: formula scaling, how pictures are drawn, and table lines.
- **Writing path and speed**: the default is 「最短书写时间」 (Shortest writing time). The written characters look the same, but the pen does not follow the normal stroke order. To keep the stroke order, choose 「保留文字笔顺」 (Keep the stroke order of text).

## 7. Preview and export

- **Preview**: on the canvas you can show or hide the frame, background, travel moves, writing regions and missing-character marks. Press `K` to preview the stroke order; the machine does not move.
- **Export**: 「导出」 (Export) in the canvas toolbar saves PDF (all pages or the current page), SVG and G-code (current page). PDF and SVG use the actual paper size, and you can choose whether to include the background.
  Ruled lines that are only for preview are not exported, and missing characters are left blank.

## 8. Writing

1. In the 「写字机」 (Machine) panel, connect the machine, move the nib to the corner of the paper and click 「设为 0 点」 (Set as zero point).
2. Click 「外框试跑」 (Frame check) and check the position of the paper.
3. Choose what to write and click 「开始书写」 (Start writing). If there are missing characters, no zero point is set or the content is outside the machine's range, the problems are listed first, with a way to deal with each.

When writing several pages, the machine stops after each page and waits for you to change the paper. The steps and precautions for the following are in [Safe operation](machine_control.md#7-safe-operation):

- pausing, changing pens, emergency stops and resuming from a checkpoint;
- double-sided writing;
- writing only a selected part;
- sounds and desktop notifications for changing paper, finishing and alarms.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/writing-dark.png">
  <img alt="Writing in progress: finished strokes are dark on the canvas, progress and time left are at the bottom, and the emergency stop button is at the top right" src="../images/writing-light.png">
</picture>

### Writing queue

Click 「加入队列」 (Add to queue) on the control bar to line up several documents. The machine stops after each one, and writes the next only after you have changed the paper and confirmed. It never goes on by itself. The queue holds up to 50 documents.
The queue writes each layout as it was when you added it, so later changes to the document do not affect it. The queue is kept when you close InkCraft.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/queue-dark.png">
  <img alt="Writing queue: 3 documents lined up, with the steps for placing the paper for the first one at the top" src="../images/queue-light.png">
</picture>

### Writing history

「历史」 (History) lists the time, duration and result of each piece of writing. Click 「重写」 (Write again) to load the content and settings used then. The machine does not start by itself.
If the original document or font has been deleted, it cannot be written again, and the reason is shown.

### Phone view

A phone on the same local network can scan a code to follow progress, pause and emergency-stop; see [Phone view](phone.md).

## 9. Settings

| Category | Contents |
| --- | --- |
| 「外观与提醒」 (Appearance and reminders) | Light and dark mode, colors, sounds and desktop notifications for paper changes and alarms |
| 「仿真与演示」 (Simulation and demo) | GRBL simulation mode, demo mode |
| 「AI」 | [AI writing](ai_writing.md), [address for AI assistants](mcp.md) |
| 「备份」 (Backup) | [Settings backup](getting_started.md#settings-backup), automatic cleanup of old layouts |
| 「更新与帮助」 (Updates and help) | Check for updates, download source and mirror, copy diagnostic information, first-use guide |

Automatic cleanup deletes only layout files that have not been used for a long time. The latest 50 layouts, and any used by the writing history or an unfinished job, are kept. Documents and fonts are not affected. If a layout that was cleaned up is needed again, it is laid out again.

## 10. Keyboard shortcuts

Press `?` in the workbench to see the shortcuts at any time. They work only while the workbench page has focus, so always have a way to physically cut the power when writing.

### Writing and windows

| Key | Action |
| --- | --- |
| `Esc` | Emergency stop while the machine is moving; otherwise close the dialog or cancel the current tool |
| `Shift+Space` | Pause or resume |
| `Alt+1`, `Alt+2`, `Alt+3` | Switch to the canvas, split view or document |
| `Alt+4` | Open or close the writing history |
| `Alt+5` | Open or close the writing queue |
| `Alt+A` | Open or close AI writing |
| `?` | Open or close the shortcut list |

### Canvas

| Key | Action |
| --- | --- |
| Left-button drag, or `Space` + drag | Move the canvas |
| Wheel, `+`, `-` | Zoom |
| `0`, `1` | Fit to window, show at actual size |
| `[`, `]` | Previous page, next page |
| `Alt+[`, `Alt+]` | Previous missing character, next missing character |
| `K` | Play or pause the stroke order preview |
| `M` | Select the part to write; hold `Shift` to add to the selection, `Alt` to subtract from it |
| `R`, `V` | Draw a writing region, drag the canvas |
| `Delete`, `Backspace` | Delete the selected region |
| `T`, `B`, `U` | Show or hide travel moves, the frame, the background |
| Arrow keys | Adjust the selected content in overlay mode; hold `Shift` for larger steps |

### Editing

| Where | Key | Action |
| --- | --- | --- |
| Document | `Ctrl+Z`, `Ctrl+Shift+Z` | Undo, redo; works when the cursor is not in an input box |
| Pen tablet entry | `Enter`, `Space` | Write the next repetition, or the next character not yet written |
| Pen tablet entry | `←`, `→` | Previous character, next character |
| Pen tablet entry | `Backspace`, `Ctrl+Z` | Undo one stroke |
| Glyph adjustment | Arrow keys | Move the selected point, stroke or whole character; hold `Shift` for larger steps |
| Glyph adjustment | `Delete`, `Backspace` | Delete the selected point or stroke |
| Glyph adjustment | `Ctrl+Z`, `Ctrl+Shift+Z` | Undo, redo |

### Moving the machine with the keyboard

First turn on 「键盘控制」 (Keyboard control) in the 「写字机」 (Machine) panel.

| Key | Action |
| --- | --- |
| `W`, `A`, `S`, `D`, arrow keys | Jog |
| `P` | Raise or lower the pen |

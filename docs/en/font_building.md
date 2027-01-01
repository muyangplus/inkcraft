# Building a handwriting font

English | [简体中文](../font_building.md)

A handwriting font is a `.hwfont` file that stores one writer's glyphs and stroke order. This document explains how to make your own font, and how to add characters, change glyphs and generate copybooks.

## 1. Choosing a method

| Method | Suitable for | What you need |
| --- | --- | --- |
| [Scans, trained on your computer](#2-building-from-scans-on-your-computer) | You have a printer and a scanner; recommended | Print collection sheets and fill them in by hand; uses only the CPU |
| [Pen tablet entry](#3-pen-tablet-entry) | You have a pen tablet, pen display or touchscreen computer | No printing or scanning |
| [Google Colab](#5-building-with-google-colab) | Running it on your computer is not convenient | A Google account; scans are uploaded to your own Google Drive |

If only a few characters are missing, you do not need to rebuild the font; see [Adding to and changing an existing font](#4-adding-to-and-changing-an-existing-font).

The `fonts/` directory of the repository comes with 3 demo fonts: 林清河 (semi-cursive regular script), 陈墨白 (semi-cursive script) and 苏工图 (technical lettering).

> Training, handwritten supplements and the legibility check have not yet been verified with real handwriting scans. Pen tablet entry has not yet been verified with a real pen tablet or stylus.

## 2. Building from scans on your computer

The scans never leave your computer. The steps are the same on Windows and Linux.

### Standard stroke-order data

InkCraft comes with the stroke order of only 62 Chinese characters. Without the standard stroke-order data, most Chinese characters that you did not write will not appear in the font, so we recommend downloading it first.

- **Download**: click 「下载笔顺数据」 (Download stroke-order data) in the 「构建新笔迹」 (Build new handwriting) window, or run the command below. It is about 30 MB, and is saved to `data/font_builder/priors/` after its checksum has been verified.
- **If you cannot reach GitHub**: download `graphics.txt` elsewhere and import it with `--from-file`, or set a mirror address with the environment variable `INKCRAFT_STROKE_DATA_URL`. The checksum is verified either way.
- **Source and license**: the data comes from the MakeMeAHanzi project under the Arphic Public License. It is not distributed with this repository.

```bash
uv run python -m hwbuilder stroke-data
```

```bash
uv run python -m hwbuilder stroke-data --from-file graphics.txt
```

### Building in the workbench

1. Open 「笔迹」 (Handwriting), click 「构建新笔迹」 (Build new handwriting) and choose 「本机训练」 (Train on this computer).
2. Choose a collection template and download the collection sheets. `quick` has only 1 page, `standard` has several, and `custom` uses your own character list. Training needs at least 20 handwritten Chinese characters; `standard` is recommended.
3. Print in color at 100% scale, then write with a black 0.5–0.7 mm gel pen. Scan in color at 300–600 DPI, keeping the positioning marks in the four corners.
4. Upload the scans, enter the writer's name, the range of characters and the number of variants per character, and start training. The 3755 common Chinese characters take about 5 minutes.
5. When it finishes, the font is added to the list of writers and becomes the current writer. In the result, check the characters that failed, and how much the error went down on characters that were not used for training.

If you only want to try the process, tick 「合成样例扫描件快速体验」 (Quick try with synthetic sample scans). You do not have to write anything.

### Legibility check

With the optional `ocr` component installed, an offline model checks the GB2312 level 1 common characters before export. Glyphs that it cannot recognize are left out and generated again. Characters that still fail are listed in the build result, and we recommend writing them again.
If your writing is loose and too many characters are rejected by mistake, untick the check in the workbench, or add `--ocr-check off` on the command line.

### GPU on your computer (experimental)

If PyTorch with CUDA support is installed, SDT-LoRA neural network fine-tuning is tried as well. It currently has no pretrained weights, and a few hundred samples are usually not enough.
Its result is used only if it beats the standard stroke order on characters that were not used for training. Otherwise the handwriting model described above is used.

### Command line

Check the GPU, PyTorch and OpenCV on your computer:

```bash
uv run python -m hwbuilder capabilities
```

Generate collection sheets and `manifest.json`:

```bash
uv run python -m hwbuilder sheets --preset quick --writer zhangsan --grid-color cyan --out ./work/sheets
```

Build and verify a font from scans. If you have no scans, replace the `--scans` line with `--demo-synthetic`:

```bash
uv run python -m hwbuilder build \
  --writer-name "张三" \
  --writer-alias "行楷·本机自建" \
  --scans ./work/scans/page_000.png \
  --manifest ./work/sheets/manifest.json \
  --engine auto \
  --variants 4 \
  --out ./fonts/zhangsan_v1.0.hwfont
```

## 3. Pen tablet entry

1. In 「笔迹」 (Handwriting), click 「手写板录字」 (Pen tablet entry), then choose to create a new font and which characters to write.
2. Write the characters one by one on the drawing pad, pressing `Enter` for the next. Each character is saved automatically. You can close the window at any time and continue later from 「接着写」 (Continue writing).
3. Click 「用 N 字生成字库」 (Create a font from N characters). You can create the font after a few dozen characters, then write more later and add them.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/handwriting-pad-dark.png">
  <img alt="Pen tablet entry: a character written on the pad on the left, with the characters to write and the number finished on the right" src="../images/handwriting-pad-light.png">
</picture>

The recorded stroke order is used for writing only if you choose 「保留文字笔顺」 (Keep the stroke order of text) in 「精调 → 书写路径与速度」 (Fine-tuning → Writing path and speed).

To write on a separate tablet, start InkCraft with `--host 0.0.0.0` so that devices on the same local network can open the page. The API has no login, so anyone on that network can control the machine and read your documents.
Do this only temporarily and on a network you fully trust, and return to the default setting afterwards. See [Using InkCraft safely](../../SECURITY.en.md#using-inkcraft-safely).

## 4. Adding to and changing an existing font

The features below are in 「笔迹 → 字库工具」 (Handwriting → Font tools). When characters are missing, you can also reach them from the missing-character bar above the canvas. Existing characters are not changed. Demo fonts are never modified; added characters and adjustments are saved to a copy.

### Writing in missing characters

1. Click 「补写」 (Write in), check the characters to add, then generate and print the collection sheets.
2. Fill them in by hand and scan them. In the same window, under 「最近的补写表」 (Recent supplement sheets), select this sheet (its number is printed at the top of the paper), upload the scans and click 「并入字库」 (Merge into font).
   With several pages, page numbers are filled in from the printed page bar code, so the order of the files does not matter. Choose the page yourself for any that were not recognized.
3. Check the glyphs that were added. You can generate another sheet for characters you did not write or that did not pass, and go back to the font as it was before if you are not satisfied.

### Adding characters on a pen tablet

Click 「手写板补字」 (Add characters on a pen tablet) and write the missing characters directly on the drawing pad. Characters that were already handwritten are not overwritten.

### Generating characters automatically

If you do not want to write by hand, InkCraft can learn from the characters already in the font and generate missing Chinese characters:

1. Click 「自动补字」 (Generate characters), choose the characters missing from the current document, missing common characters, or enter your own, then click 「生成预览」 (Generate preview).
2. Compare them with the characters already in the font, click the ones you do not like to remove them, then click 「加入字库」 (Add to font).

At least 20 usable Chinese characters are needed to learn the handwriting. Generated characters have separate strokes, because joined strokes cannot be learned. They are marked 「自动生成」 (Generated automatically) in the glyph list, and are replaced if you write the same character by hand later.
Punctuation, letters and digits cannot be generated automatically.

### Adjusting glyphs

1. Click 「查看与微调字形」 (View and adjust glyphs), open a character and click 「微调」 (Adjust) on the variant you want to change.
2. Use 「移动」 (Move) to move, scale and rotate a stroke or the whole character, 「调点」 (Edit points) to drag, add and delete points, and 「加笔」 (Add stroke) to draw a new stroke. On the right you can change the stroke order and the starting direction, and see how it will actually be written.
3. Saving changes only this variant. You can go back to how it was before the first change at any time.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/glyph-edit-dark.png">
  <img alt="Adjusting glyphs: one stroke of a character is selected, with the stroke order and the written result on the right" src="../images/glyph-edit-light.png">
</picture>

### Generating a copybook

Click 「生成字帖」 (Generate copybook) to make an A4 PDF with the current writer's characters as models, on 田字格 (cross grid), 米字格 (cross and diagonal grid) or plain square grids. The text comes from the current document by default. The page style is either 「逐字练习」 (Character by character) or 「通篇临摹」 (Copy the full text).

The machine can also write the model characters. Either let it draw the box borders as well, or tick 「只印格子」 (Print grid only), print at actual size, then place the sheet on the machine to write the models.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../images/copybook-dark.png">
  <img alt="Copybook: page style and grid settings on the left, with a preview of the practice sheet on the right" src="../images/copybook-light.png">
</picture>

## 5. Building with Google Colab

1. In the 「构建新笔迹」 (Build new handwriting) window, switch to 「云端构建 (Google Colab)」 (Build in the cloud), upload the scans and download the Colab bundle `inkcraft_colab_bundle.zip`.
   It contains 3 notebooks, the source code they need, configuration files, `manifest.json` and the scans.
2. Extract it to Google Drive and run these in Colab, in order:

   | Notebook | Purpose |
   | --- | --- |
   | [`01_generate_sheets.ipynb`](../../colab_builder/notebooks/01_generate_sheets.ipynb) | Generate the collection sheet PDF and `manifest.json` |
   | [`02_scan_to_trajectories.ipynb`](../../colab_builder/notebooks/02_scan_to_trajectories.ipynb) | Recognize page numbers, straighten scans, cut out characters, recover the stroke order, and export `review.html` for you to check |
   | [`03_train_and_export.ipynb`](../../colab_builder/notebooks/03_train_and_export.ipynb) | Learn the handwriting, generate variants, check quality, then export and verify the `.hwfont` file |

3. Download the resulting `.hwfont` file and import it as described in the next section.

The requirements for printing, writing and scanning the collection sheets are the same as when building on your computer.

## 6. Importing and backing up fonts

- **Import**: drag a `.hwfont` file into 「笔迹」 (Handwriting), or copy it to `fonts/`. No restart is needed.
- **Update**: importing a new version of the same writer's font replaces the old file, so back it up first if you want to keep it. If you build a new font with an existing name, a number is added to the new one and the old font is kept.
- **Backup**: a settings backup does not include fonts. Copy the `fonts/` directory separately.

For the build process, quality criteria and test data, see [Architecture](architecture.md#10-building-handwriting-fonts).

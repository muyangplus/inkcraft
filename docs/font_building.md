# 构建笔迹字库

[English](en/font_building.md) | 简体中文

笔迹字库是一个 `.hwfont` 文件，保存一位书写者的字形和笔顺。本文说明如何制作自己的字库，以及怎样补字、改字和生成字帖。

## 1. 选择制作方式

| 方式 | 适合的情况 | 需要准备 |
| --- | --- | --- |
| [扫描件，本机训练](#2-用扫描件在本机构建) | 有打印机和扫描仪；推荐 | 打印并手写采集表；只用 CPU |
| [手写板录字](#3-手写板录字) | 有手写板、手写屏或触屏电脑 | 不用打印和扫描 |
| [Google Colab](#5-用-google-colab-构建) | 不方便在本机运行 | Google 账号；扫描件会上传到你自己的 Google Drive |

只缺几个字时不必重新构建，见[补充和修改已有字库](#4-补充和修改已有字库)。

仓库的 `fonts/` 目录自带 3 套演示字库：林清河（行楷）、陈墨白（行书）和苏工图（工程体）。

> 训练、补写和识字检查尚未用真实手写扫描件验证，手写板录字尚未用真实的手写板和触屏笔验证。

## 2. 用扫描件在本机构建

扫描件不离开本机，Windows 与 Linux 的步骤相同。

### 标准笔顺数据

程序自带的汉字笔顺只有 62 个。没有标准笔顺数据时，没写过的汉字大多不会出现在字库里，所以建议先下载。

- **下载**：在「构建新笔迹」窗口中点击「下载笔顺数据」，或运行下方的命令。约 30 MB，核对校验值后保存到 `data/font_builder/priors/`。
- **无法访问 GitHub 时**：在别处下载 `graphics.txt`，再用 `--from-file` 导入；也可用环境变量 `INKCRAFT_STROKE_DATA_URL` 指定镜像地址。两种方式都会核对校验值。
- **来源与授权**：数据来自 MakeMeAHanzi 项目，按 Arphic Public License 授权，不随本仓库分发。

```bash
uv run python -m hwbuilder stroke-data
```

```bash
uv run python -m hwbuilder stroke-data --from-file graphics.txt
```

### 在工作台中构建

1. 打开「笔迹」，点击「构建新笔迹」，选择「本机训练」。
2. 选择采集模板并下载采集表：`quick` 只有 1 页，`standard` 有多页，`custom` 使用自己的字表。训练至少需要 20 个手写汉字，建议用 `standard`。
3. 用彩色、100% 比例打印，再用 0.5–0.7 mm 的黑色中性笔书写。以 300–600 DPI 彩色扫描，保留四角的定位标记。
4. 上传扫描件，填写书写者名称、字库范围和每字异形数，开始训练。3755 个常用汉字约需 5 分钟。
5. 完成后，字库自动加入书写者列表并设为当前书写者。请查看结果中列出的不合格字，以及在没参与训练的字上误差减少了多少。

只想试一遍流程时，可勾选「合成样例扫描件快速体验」，不需要自己手写。

### 识字检查

安装 `ocr` 可选组件后，导出前会用离线模型检查 GB2312 一级常用字。认不出的字形不入库，并重新生成；仍不合格的字列在构建结果里，建议重写。
字迹较草、误拦较多时，可在工作台中取消勾选，或在命令行中加上 `--ocr-check off`。

### 本机 GPU（实验性）

已安装支持 CUDA 的 PyTorch 时，会额外尝试 SDT-LoRA 神经网络微调。它目前没有预训练权重，几百个样本通常不够；
只有在没参与训练的字上优于标准笔顺时才会采用，否则自动改用上面的笔迹模型。

### 命令行

检查本机的 GPU、PyTorch 和 OpenCV：

```bash
uv run python -m hwbuilder capabilities
```

生成采集表和 `manifest.json`：

```bash
uv run python -m hwbuilder sheets --preset quick --writer zhangsan --grid-color cyan --out ./work/sheets
```

用扫描件构建并校验字库。没有扫描件时，可把 `--scans` 一行换成 `--demo-synthetic`：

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

## 3. 手写板录字

1. 在「笔迹」中点击「手写板录字」，选择新建字库和要写的字。
2. 在画板上逐字书写，按 `Enter` 写下一个。每个字自动保存，可随时关闭，下次从「接着写」继续。
3. 点击「用 N 字生成字库」。可以先写几十个字就生成，以后接着写，再加进去。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/handwriting-pad-dark.png">
  <img alt="手写板录字：左侧画板上写了一个「书」，右侧列出要写的字和已写的数量" src="images/handwriting-pad-light.png">
</picture>

录下的笔顺只在「精调 → 书写路径与速度」选择「保留文字笔顺」时用于书写。

要在另一台平板上写，须用 `--host 0.0.0.0` 启动，让同一局域网内的设备能打开页面。接口没有登录验证，同一网络中的任何人都能控制写字机和读取文稿，
因此只应在完全信任的网络中临时这样做，写完后恢复默认设置，见[安全须知](../SECURITY.md#使用安全须知)。

## 4. 补充和修改已有字库

以下功能在「笔迹 → 字库工具」中，发现缺字时也可从画布上方的缺字导航条进入。原有的字不会改变；演示字库不会被修改，补写和微调的结果存到它的副本。

### 缺字补写

1. 点击「补写」，核对要补的字，生成采集表并打印。
2. 手写后扫描。在同一窗口的「最近的补写表」中选中这张表（编号印在纸的上方），上传扫描件并点击「并入字库」。
   多页时按印好的页码条自动填写页码，文件顺序不限；没认出的需手动选择。
3. 核对加入的字形。没写或没通过的字可再生成一张表，不满意时可恢复到补写前。

### 手写板补字

点击「手写板补字」，直接在画板上写出缺少的字。已手写过的字不会被覆盖。

### 自动补字

不想手写时，可从字库已有的字学习笔迹，自动生成缺少的汉字：

1. 点击「自动补字」，选择当前文稿的缺字、缺少的常用字，或自己输入，再点击「生成预览」。
2. 与字库原有的字对比，点一下去掉不满意的字，再点击「加入字库」。

至少需要 20 个可用的汉字才能学习笔迹。生成的字逐笔分开，学不到连笔，在字形列表中标为「自动生成」；以后手写补写同一个字会替换它。
标点、字母和数字不能自动生成。

### 微调字形

1. 点击「查看与微调字形」，打开一个字，对要改的异形点击「微调」。
2. 「移动」用来移动、缩放、旋转一笔或整字，「调点」用来拖动和增删点，「加笔」用来画新的一笔。右侧可调整笔顺和起笔方向，并查看实际书写效果。
3. 保存只改这一个异形，可随时恢复到第一次修改前。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/glyph-edit-dark.png">
  <img alt="微调字形：选中「书」的一笔，右侧是笔顺和实际书写效果" src="images/glyph-edit-light.png">
</picture>

### 生成字帖

点击「生成字帖」，用当前书写者的字作范字，生成田字格、米字格或方格的 A4 PDF。文字默认取自当前文稿，版式有「逐字练习」和「通篇临摹」。

范字也可由写字机书写：连方格边线一起写；或先勾选「只印格子」并按实际大小打印，再放上写字机写范字。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/copybook-dark.png">
  <img alt="字帖生成：左侧设置版式和格子，右侧预览田字格字帖" src="images/copybook-light.png">
</picture>

## 5. 用 Google Colab 构建

1. 在「构建新笔迹」窗口中切换到「云端构建 (Google Colab)」，上传扫描件，下载 Colab 任务包 `inkcraft_colab_bundle.zip`。
   其中有 3 份 Notebook、所需源码、配置文件、`manifest.json` 和扫描件。
2. 解压到 Google Drive，在 Colab 中依次运行：

   | Notebook | 作用 |
   | --- | --- |
   | [`01_generate_sheets.ipynb`](../colab_builder/notebooks/01_generate_sheets.ipynb) | 生成采集表 PDF 与 `manifest.json` |
   | [`02_scan_to_trajectories.ipynb`](../colab_builder/notebooks/02_scan_to_trajectories.ipynb) | 识别页码、矫正扫描件、切字、恢复笔顺，并导出供人工复核的 `review.html` |
   | [`03_train_and_export.ipynb`](../colab_builder/notebooks/03_train_and_export.ipynb) | 学习笔迹、生成异形、质检，导出并校验 `.hwfont` |

3. 下载生成的 `.hwfont`，按下一节导入。

采集表的打印、书写和扫描要求与本机构建相同。

## 6. 导入与备份字库

- **导入**：在「笔迹」中拖入 `.hwfont` 文件，或把文件复制到 `fonts/`，不需要重启。
- **更新**：导入同一书写者的新版字库会替换旧文件，需要保留旧版时请先备份。用已有名称重新构建时，新字库自动加编号，旧字库保留。
- **备份**：设置备份不包含字库，请另行复制 `fonts/` 目录。

构建流程、质检条件和测试数据见[架构说明](architecture.md#10-笔迹字库构建)。

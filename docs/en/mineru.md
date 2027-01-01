# Parsing PDFs with MinerU (optional)

English | [简体中文](../mineru.md)

By default, InkCraft parses PDFs with PyMuPDF, which handles ordinary vector PDFs. For scanned PDFs, or PDFs with complex formulas and tables, you can also install MinerU and parse them on your own computer.
If MinerU is not installed, or fails altogether, PyMuPDF is used automatically.

InkCraft uses only MinerU's `pipeline` backend. It does not use the VLM backends, which reserve a proportion of video memory in advance, so that one GPU can be shared with layout and the browser.
An NVIDIA GPU with 8 GB of video memory or more is recommended. Without a GPU, you can set MinerU to use the CPU.

On Windows, just double-click `安装MinerU_GPU解析.bat`; see
[Installing and using InkCraft on Windows](../../windows/README_WINDOWS.en.md#2-parsing-with-mineru-optional). The steps below are for Linux.

## 1. Installation

MinerU goes into its own virtual environment, so its dependencies and InkCraft's do not affect each other. Run the commands below in the root directory of the repository.

```bash
uv venv runtime/mineru-venv --python 3.11
uv pip install --python runtime/mineru-venv/bin/python "mineru[pipeline]>=2.5,<3"
```

Keep the version limit: InkCraft is written for the output of MinerU 2.x. Version 4.x no longer has the `pipeline` extra and its output format is different.

Download the offline models:

```bash
runtime/mineru-venv/bin/mineru-models-download
```

## 2. Configuration

Copy the configuration template:

```bash
cp config/mineru.env.example config/mineru.env
```

| Variable | Default | Description |
| --- | --- | --- |
| `MINERU_DEVICE_MODE` | `cuda` | `cuda` or `cpu`; with `cpu`, the GPU is not tried |
| `MINERU_VIRTUAL_VRAM_SIZE` | `8` | Video memory budget per chunk in GB, at least 2; lower it if your GPU has less memory |
| `MINERU_CHUNK_PAGES` | `10` | Pages per chunk, at least 1; chunks are parsed one after another |
| `MINERU_MODEL_SOURCE` | `local` | `local` uses the downloaded models and does not go online |
| `INKCRAFT_MINERU_PYTHON` | Empty | Path of the Python in the MinerU environment; leave it empty if MinerU is in `runtime/mineru-venv`, where it is found automatically |

The configuration is read when you start with `python -m inkcraft`, so restart after changing it. The order of precedence, from high to low, is system environment variables, `.env`, `config/mineru.env`.
Neither file is read when you start the backend directly with `uvicorn`; use system environment variables instead.

If a chunk fails, it is split in half and retried with a lower video memory budget. If it still fails, the CPU is used.

## 3. Measuring peak video memory

The monitoring script reads `nvidia-smi` every 200 milliseconds. Use it to confirm that peak video memory stays under a limit while parsing a PDF with many pages. For example, with 12 GB of video memory and a limit of 8.5 GB:

```bash
uv run python scripts/bench_mineru_vram.py \
  --pdf /path/to/sample_50p.pdf \
  --chunk-pages 10 \
  --max-vram-gb 8.5 \
  --json-report /tmp/mineru_vram_report.json
```

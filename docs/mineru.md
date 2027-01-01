# 用 MinerU 解析 PDF（可选）

[English](en/mineru.md) | 简体中文

墨迹工坊默认用 PyMuPDF 解析 PDF，可处理常规的矢量 PDF。对扫描版或公式、表格复杂的 PDF，可以另外安装 MinerU，在本机解析。
没有安装 MinerU，或 MinerU 整体失败时，自动使用 PyMuPDF。

墨迹工坊只使用 MinerU 的 `pipeline` 后端，不使用按比例预占显存的 VLM 后端，以便与排版和浏览器共用一块显卡。
建议使用显存 ≥ 8 GB 的 NVIDIA GPU；没有显卡时也可以设为 CPU。

Windows 用户可直接双击 `安装MinerU_GPU解析.bat`，见
[Windows 安装与使用](../windows/README_WINDOWS.md#2-mineru-解析可选)。以下步骤用于 Linux。

## 1. 安装

MinerU 装在单独的虚拟环境中，与墨迹工坊的依赖互不影响。以下命令在仓库根目录执行。

```bash
uv venv runtime/mineru-venv --python 3.11
uv pip install --python runtime/mineru-venv/bin/python "mineru[pipeline]>=2.5,<3"
```

请保留版本限制：墨迹工坊按 MinerU 2.x 的输出编写，4.x 已没有 `pipeline` 组件，输出格式也不同。

下载离线模型：

```bash
runtime/mineru-venv/bin/mineru-models-download
```

## 2. 配置

复制配置模板：

```bash
cp config/mineru.env.example config/mineru.env
```

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `MINERU_DEVICE_MODE` | `cuda` | `cuda` 或 `cpu`；设为 `cpu` 时不尝试 GPU |
| `MINERU_VIRTUAL_VRAM_SIZE` | `8` | 单块的显存预算（GB），最小 2；显存较小时请调低 |
| `MINERU_CHUNK_PAGES` | `10` | 每块页数，最小 1；各块依次解析 |
| `MINERU_MODEL_SOURCE` | `local` | `local` 表示使用已下载的模型，不联网 |
| `INKCRAFT_MINERU_PYTHON` | 空 | MinerU 环境中的 Python 路径；装在 `runtime/mineru-venv` 时留空，会自动查找 |

配置在用 `python -m inkcraft` 启动时读取，修改后需重启。优先级由高到低为系统环境变量、`.env`、`config/mineru.env`。
用 `uvicorn` 直接启动后端时，两个文件都不读取，请改用系统环境变量。

某一块解析失败时，自动拆成两半并降低显存预算重试，仍失败则改用 CPU。

## 3. 测量显存峰值

监控脚本每 200 毫秒读取一次 `nvidia-smi`，用来确认解析多页 PDF 时的显存峰值不超过上限。以 12 GB 显存、上限 8.5 GB 为例：

```bash
uv run python scripts/bench_mineru_vram.py \
  --pdf /path/to/sample_50p.pdf \
  --chunk-pages 10 \
  --max-vram-gb 8.5 \
  --json-report /tmp/mineru_vram_report.json
```

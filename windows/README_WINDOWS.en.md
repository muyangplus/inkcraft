# Installing and using InkCraft on Windows

English | [简体中文](README_WINDOWS.md)

This document covers installing and updating the portable package for Windows 10/11, and common problems. The package already contains the workbench page and demo fonts. You do not need to install Python or Node.js first.

> The install script, start script and automatic updates have not yet been verified on a real Windows computer. If you run into a problem, please [report it](../docs/en/troubleshooting.md#6-reporting-a-problem).

## 1. Installation and startup

1. Download `inkcraft-windows-portable.zip` from the [releases page](https://github.com/muyangplus/inkcraft/releases) and extract it to a local directory. We recommend a path with only English letters, such as `D:\inkcraft\`.
2. Double-click `安装Windows环境.bat` (install the Windows environment) in the root directory and wait for it to finish:
   - it installs uv and a separate Python 3.12;
   - it creates `.venv` and installs the dependencies, including the text recognition component, using the Tsinghua PyPI mirror by default;
   - it then checks the installation.
3. Double-click `启动墨迹工坊.bat` (start InkCraft) in the root directory. The workbench opens in your browser. The default port is `8765`; if it is in use, a later port is used. Closing the start window stops InkCraft.

The first time, you can go through the workflow on the simulator; see [Installation and startup](../docs/en/getting_started.md#4-first-use).

## 2. Parsing with MinerU (optional)

The basic installation handles ordinary Word documents and vector PDFs. For scanned PDFs, or PDFs with complex formulas and tables, you can also install MinerU and parse them on your own GPU:

1. Install the NVIDIA graphics driver (compatible with CUDA 12.x; 8 GB of video memory or more is recommended).
2. Double-click `安装MinerU_GPU解析.bat` (install MinerU GPU parsing) in the root directory. It creates a separate environment in `runtime\mineru-venv` and writes its configuration to `.env`, without changing the other settings there.
3. If your GPU does not have 12 GB of video memory, change `MINERU_VIRTUAL_VRAM_SIZE` (`8` by default) in `.env` and restart.

[Parsing with MinerU](../docs/en/mineru.md#2-configuration) explains each setting.

## 3. Connecting the machine

1. Plug in the machine's USB cable. If a yellow exclamation mark appears under “Ports (COM & LPT)” in Device Manager, install the CH340 or CP210x USB serial driver.
2. Follow [First connection](../docs/en/machine_control.md#1-first-connection) to choose a machine profile, connect and check the directions. Start writing only after a successful frame check.

## 4. Updating

- By default, InkCraft checks for new versions and downloads them automatically (about 1 minute after starting, then once a day), then installs them the next time you start it with `启动墨迹工坊.bat`. In 「设置 → 更新与帮助」 (Settings → Updates and help) you can see what is new, update immediately or turn off automatic updates. The first time you open the page after an update, it shows what changed.
- Nothing is downloaded or installed while writing. If a job is unfinished, automatic updates wait until it is done. `data\`, `.env`, your own handwriting fonts and any files you changed in `config\` are kept.
- By default, the package is downloaded from the fastest of the project website, GitHub and the GitHub mirrors, moving on to the next if one fails or is too slow. The website's log records the IP address of whoever downloads, and the mirrors are run by third parties. In 「设置 → 更新与帮助」 (Settings → Updates and help), 「下载来源」 (Download source) and 「镜像」 (Mirror) let you always use one place, in which case a failed download does not move on to another. The website only has stable versions; pre-releases can only be downloaded from GitHub or a mirror. You can also enter an HTTP proxy (such as `http://127.0.0.1:7890`).
- If an update fails, the previous version is restored automatically and the reason is shown in 「设置 → 更新与帮助」 (Settings → Updates and help).
- Versions 2.1.0 and earlier have no update feature, so you need to download a new version by hand once: extract it to a new directory, then copy `data\`, `.env` and your own fonts from the old directory.

## 5. Common problems

- **PowerShell says that a script cannot be loaded**: double-click the `.bat` file instead. It already uses `-ExecutionPolicy Bypass`, so you do not need to change the system policy.
- **Installation stops and says that a step failed**: check your network as the window suggests, then double-click the same install file again. It rebuilds the environment; `data\` and your fonts are not affected.
- **MinerU 4.x is already installed**: only 2.x is supported, so run `安装MinerU_GPU解析.bat` (install MinerU GPU parsing) again.
- **The Tsinghua mirror cannot be reached**: run `.\windows\install_windows.ps1` in PowerShell (without a mirror parameter it uses the official source).
- **The phone cannot open the progress page**: check the Windows firewall; see [Phone view](../docs/en/phone.md#3-the-phone-cannot-open-the-page).
- **How to make your own font**: you need no GPU and nothing extra to install; see [Building a handwriting font](../docs/en/font_building.md).

For other problems, see [Troubleshooting](../docs/en/troubleshooting.md).

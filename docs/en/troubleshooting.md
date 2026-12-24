# Troubleshooting

English | [简体中文](../troubleshooting.md)

This document lists what to do by symptom. If the machine behaves abnormally, press the emergency stop and cut the power before you look for the cause.

## 1. Startup and the page

| Symptom | What to do |
| --- | --- |
| The home page returns 404 | The workbench page has not been built yet; see [Installation and startup](getting_started.md#build-the-workbench-page) |
| The port is in use | Add `--auto-port` to use another port automatically, or choose one with `--port` |
| Requests are rejected when you open InkCraft with a domain name | Add the address with that domain to `INKCRAFT_ALLOWED_ORIGINS`, after reading [Using InkCraft safely](../../SECURITY.en.md#using-inkcraft-safely) |
| Changes to `.env` have no effect | Restart InkCraft. Variables with the same name already set in the system take precedence; `.env` is not read when you start directly with `uvicorn` |
| Windows says that a script cannot be loaded, or a download from the mirror fails | See [Installing and using InkCraft on Windows](../../windows/README_WINDOWS.en.md#5-common-problems) |

## 2. Documents and layout

| Symptom | What to do |
| --- | --- |
| Photo import says that the recognition component is missing | Install the optional `ocr` component and restart; see [Installation and startup](getting_started.md#2-installation) |
| A scanned PDF is recognized only partly, or formulas or tables are garbled | Install [MinerU](mineru.md), or use 「拍照导入」 (Import from photos) to get only the text |
| There are red dashed boxes on the canvas | The font does not have these characters, and they will be left blank. You can [write them in or generate them](font_building.md#4-adding-to-and-changing-an-existing-font), or choose another writer |
| A formula shows its commands as plain text | That LaTeX command is not supported; write the formula differently |
| Writing takes longer after adding bold | Bold writes strokes several times. In 「纸张 → 重点标记」 (Paper → Emphasis) you can reduce the number of passes or turn it off |
| A message says that the layout has been cleaned up | Layouts not used for a long time are cleaned up automatically; just lay the document out again. You can turn off automatic cleanup in 「设置 → 备份」 (Settings → Backup) |

## 3. Connecting the machine

| Symptom | What to do |
| --- | --- |
| No serial port is found | Check the USB cable (it must support data) and the driver; common chips are CH340 and CP210x. On Windows, look for a yellow exclamation mark in Device Manager |
| Linux says that you have no permission for the serial port | Add your user to the group that owns the port (usually `dialout`), log in again, then connect |
| The machine does not move after you click 「连接」 (Connect) | Check whether the serial port is set to 「仿真机」 (Simulator); the top bar then shows 「仿真」 (Simulation) |
| The machine moves in the opposite direction | Change the machine axis directions in 「机器参数」 (Machine parameters); see [First connection](machine_control.md#1-first-connection) |
| Nothing changes after you edit the machine profile | A profile saved while writing takes effect only after you reconnect the machine |

## 4. Writing

| Symptom | What to do |
| --- | --- |
| Writing cannot be started | Read the explanation in the control bar at the bottom. Common causes are that no machine is connected, the content is outside the machine's range, or the zero point has not been set again after the firmware steps changed |
| The written size is wrong | Do a [size calibration](machine_control.md#size-calibration) |
| Lines are broken, too heavy or shaky | Choose a suitable pressure and speed with the [pen-down test](machine_control.md#pen-down-test) |
| Different colors do not line up | Measure and save the [nib offset](machine_control.md#nib-offset) |
| Characters fall outside the boxes of a form | Do a size calibration first, then a [paper alignment](machine_control.md#6-paper-alignment) |
| Strokes are not written in the normal order | By default, strokes are arranged for the shortest writing time. Choose 「保留文字笔顺」 (Keep the stroke order of text) in 「精调 → 书写路径与速度」 (Fine-tuning → Writing path and speed) |
| Writing cannot continue after an emergency stop or alarm | Remove the cause, unlock and set the zero point again, then follow [Resuming from a checkpoint](machine_control.md#resuming-from-a-checkpoint) |
| The message 「急停没有送达」 (Emergency stop not delivered) appears | Cut the power to the machine immediately |

## 5. Other features

- **The phone cannot open the page**: see [Phone view](phone.md#3-the-phone-cannot-open-the-page).
- **AI writing reports an error**: see [AI writing](ai_writing.md#6-troubleshooting).
- **The AI assistant cannot connect**: make sure that InkCraft is running, and use the address shown in 「设置 → AI」 (Settings → AI); see [Connecting an AI assistant](mcp.md#1-connecting).
- **An update fails**: InkCraft keeps or restores the previous version and shows the reason in 「设置 → 更新与帮助」 (Settings → Updates and help). If the download fails, try another download source.

## 6. Reporting a problem

If none of this helps, open an [Issue](https://github.com/muyangplus/inkcraft/issues) and include:

1. The text you get from 「复制诊断信息」 (Copy diagnostic information) in 「设置 → 更新与帮助」 (Settings → Updates and help). It contains no file names, paths or document contents.
2. The log in `data/logs/` for the day of the problem. Logs may contain file names and local paths, so check them before you send them.
3. The model of your machine and its firmware version.

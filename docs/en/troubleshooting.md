# Troubleshooting

English | [简体中文](../troubleshooting.md)

This document lists what to do by symptom. If the machine behaves abnormally, press the emergency stop and cut the power before you look for the cause.

## 1. Startup and the page

| Symptom | What to do |
| --- | --- |
| The home page returns 404 | The workbench page has not been built yet; see [Installation and startup](getting_started.md#2-installation) |
| The port is in use | Add `--auto-port` to use another port automatically, or choose one with `--port` |
| Requests are rejected when you open InkCraft with a domain name | Add the address with that domain to `INKCRAFT_ALLOWED_ORIGINS`, after reading [Using InkCraft safely](../../SECURITY.en.md#using-inkcraft-safely) |
| Changes to `.env` have no effect | Restart InkCraft. Variables with the same name already set in the system take precedence; `.env` is not read when you start directly with `uvicorn` |
| Windows says that a script cannot be loaded, or a download from the mirror fails | See [Installing and using InkCraft on Windows](../../windows/README_WINDOWS.en.md#5-common-problems) |

## 2. Documents and layout

| Symptom | What to do |
| --- | --- |
| Photo import says that the recognition component is missing | Install the optional `ocr` component and restart; see [Installation and startup](getting_started.md#2-installation) |
| A scanned PDF is recognized only partly, or formulas or tables are garbled | Install [MinerU](mineru.md), or use 「拍照导入」 (Import from photos) to get only the text |
| MinerU is installed but has no effect | Make sure that it is MinerU 2.x, because 4.x is not supported; see [Parsing with MinerU](mineru.md#1-installation). Restart after changing its configuration |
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
- **An update fails**: InkCraft keeps or restores the previous version and shows the reason in 「设置 → 更新与帮助」 (Settings → Updates and help). If the download fails, set 「下载来源」 (Download source) back to automatic, or enter an HTTP proxy.

## 6. Reporting a problem

If none of this helps, open an [Issue](https://github.com/muyangplus/inkcraft/issues). Do not report security vulnerabilities in public; report them privately as described in the [Security policy](../../SECURITY.en.md#reporting-a-vulnerability).

### Before you report

- If the machine behaves abnormally, press the emergency stop and cut the power first. Do not trigger the problem again on a real machine just to collect more material.
- Update to the latest version and check that the problem is still there.
- Search the [Issues](https://github.com/muyangplus/inkcraft/issues?q=is%3Aissue) for the error message, including closed ones. If the problem has already been reported, add your details there instead of opening a new Issue.
- If the problem has nothing to do with real movement, try it again on the [simulator](getting_started.md#4-first-use) if you can, and say whether it happens there too.

### How to report

1. Open [Issues](https://github.com/muyangplus/inkcraft/issues), click "New issue" and choose "Bug report (English)". Report one problem per Issue.
2. In the title, say where the problem is and what happens, for example "Second table column is missing characters after importing a Word file" rather than "Does not work".
3. List every step from opening InkCraft to the problem, what you expected and what happened, and whether it happens every time or only sometimes. Copy error messages in full.
4. Click 「设置 → 更新与帮助 → 复制诊断信息」 (Settings → Updates and help → Copy diagnostic information) and paste the text into the form. It contains only the version, system and machine state, with no file names, paths or document contents.
5. Attach the material listed below, check that it contains no personal information, and submit. Please watch for replies, because the maintainer may need more information.

### What to attach

| Problem | Material |
| --- | --- |
| InkCraft does not start, or installing or updating fails | All the text in the startup window, your operating system and how you installed InkCraft (Windows portable package or source). There is no diagnostic information in this case, so state the version |
| The interface looks wrong or does not respond | A screenshot of the whole window, and the red errors under "Console" after pressing `F12` in the browser |
| Import, recognition or layout gives a wrong result | The smallest document that shows the problem, a screenshot of the canvas, and the layout mode you used |
| The result on paper is wrong | A photo of the paper with a ruler beside it, a screenshot of the same page on the canvas, the machine's model and firmware version, and the type of pen |
| Connecting fails, an alarm occurs or writing stops partway | The machine's model and firmware version, and the serial log: click 「日志」 (Log) at the bottom left of the workbench, then 「复制」 (Copy). It keeps only the latest 500 lines, so copy it soon |
| Making a handwriting font or adding characters | The step that failed, the characters affected and screenshots of the glyphs |

Except for problems with how the interface looks, also attach the [log](getting_started.md#7-logs) for the day of the problem and state the time it happened. Logs are in `data/logs/`.
GitHub does not accept `.jsonl` files, so change the extension to `.txt` before uploading.

### Protecting your privacy

Issues are public. Even if you delete one later, others may already have seen it.

- Logs may contain file names and local paths, and screenshots may show document contents. Check them and cover anything private.
- Do not upload documents or handwriting scans with real names, student numbers or signatures. Use a sample with unrelated content that still shows the problem.
- Do not upload the whole `data/` directory or `.env`; they may contain your AI writing key.

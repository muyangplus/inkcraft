# Security policy

English | [简体中文](SECURITY.md)

## Supported versions

| Version | Receives security fixes |
| --- | --- |
| 2.x (`main` branch) | ✅ |
| 1.x and earlier | ❌ |

## Reporting a vulnerability

**Do not report security problems in a public Issue.**

Use GitHub's private vulnerability reporting: go to
[Security → Advisories → Report a vulnerability](https://github.com/muyangplus/inkcraft/security/advisories/new)
in the repository. Please include as much of the following as you can:

- the affected version or commit, and your environment;
- the type of vulnerability and its impact;
- steps to reproduce it, or a proof of concept (PoC);
- the fix you suggest (optional).

The maintainer, muyangplus, will confirm receipt **within 7 days** and tell you the plan after assessing the report. Please do not publish details before a fix is released.
After the release, you will be thanked in the release notes if you wish to be named.

## Using InkCraft safely

InkCraft directly drives a device that physically moves, and runs a web service on your computer. Please note:

- **Listens only on this computer**: by default the service listens only on `127.0.0.1`. The API has no login, and it can send raw serial commands (`/machine/raw`) and accept file uploads.
  **Do not** expose it to the internet, and do not normally open it to the local network with `--host 0.0.0.0`. Do so only temporarily and on a network you fully trust, for example for
  [pen tablet entry](docs/en/font_building.md#3-pen-tablet-entry) on a separate tablet, and return to the default setting afterwards.
- **Cross-site requests**: the service rejects write operations and WebSocket connections started by other websites. It accepts only same-origin pages and local pages
  (`localhost` / `127.0.0.1`). To allow a frontend at another address, use the environment variable `INKCRAFT_ALLOWED_ORIGINS`
  (separated by commas, such as `http://192.168.1.5:5173`).
  If you open the workbench itself with a public domain name, add that domain to this variable too, or requests will be rejected. IP addresses, single-label host names and local network names such as `.local` and `.lan`
  are not affected.
- **Phone view**: off by default. When it is on, only the phone page is offered to the local network, on its own port; the workbench and the rest of the API are not opened up. A phone has to be paired by scanning a QR code on the computer,
  and can only see progress, pause and emergency-stop. The connection is not encrypted. Anyone on the same network who can intercept traffic can see document names and progress, and might be able to misuse a pairing. So turn it on only on a network you trust,
  and do not set up port forwarding. When you are done, turn it off in 「写字机 → 手机查看」 (Machine → Phone view); quitting InkCraft also turns it off. See [Phone view](docs/en/phone.md).
- **Automatic updates**: only packages that match the SHA-256 published by GitHub are installed, including those downloaded from the project website or a mirror. By default, the list of mirrors is fetched from the project website (`www.muyangplus.top`),
  and before a download a small part is fetched from the website, GitHub and each third-party mirror to compare their speed; the fastest is then used. The list only decides where to download from, never what is installed. The website and the mirrors learn your IP address and which file you download, and the website's log records the IP address of every visitor. If you do not want this, go to 「设置 → 更新与帮助」 (Settings → Updates and help) and set 「下载来源」 (Download source) to 「GitHub」 and 「镜像」 (Mirror) to 「直连（不用镜像）」 (Directly, no mirror). This does not protect you if the repository that updates come from has itself been tampered with,
  so use only a repository you trust. Update settings and installation are available only on this computer. You can turn updates off in 「设置 → 更新与帮助」 (Settings → Updates and help).
- **AI assistants**: the local MCP service (`/mcp`) accepts connections only from local addresses, and its tools cannot start writing or move the machine.
  An AI can read and change documents, and import local files by path. If you do not need it, turn it off with `--no-mcp`. See [Connecting an AI assistant](docs/en/mcp.md).
- **AI writing**: off by default. When it is on, each click on 「生成」 (Generate) sends your instructions and the chosen document text to the provider you entered. The key is stored in plain text in `data/ai_key.json`
  (readable only by you on Linux and macOS; on Windows the permissions of the data directory apply). The API, logs and diagnostic information never reveal it. AI writing works only on this computer
  and cannot control the machine. See [AI writing](docs/en/ai_writing.md).
- **Untrusted files**: uploaded DOCX, PDF, ZIP and `.hwfont` files are parsed on your computer. Open only files from sources you trust.
- **Safety of people and equipment**: when you first connect a new machine, jog it and run a frame check to confirm the directions and range. Keep the emergency stop within reach while writing,
  and never put your hands into the work area while the machine is moving.
- **Credentials and privacy**: do not commit `.env`, `data/` (including uploaded documents, the database, logs and the AI writing key) or scans of personal handwriting to a repository, and do not share them with others.

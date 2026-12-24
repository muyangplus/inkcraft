# 接入 AI 助手（MCP）

[English](en/mcp.md) | 简体中文

墨迹工坊内置 [MCP](https://modelcontextprotocol.io) 服务。Claude、Cursor、VS Code 等支持 MCP 的 AI 助手接入后，
可以替你新建或导入文稿、排版、检查效果，再把排好的稿子送到工作台。

AI **不能**启动书写，也不能移动写字机，由你在工作台核对后点击「开始书写」。AI 可以暂停和急停。

## 1. 连接

先启动墨迹工坊并保持运行，MCP 地址为 `http://127.0.0.1:8765/mcp`（以「设置 → AI」中显示的为准）。

**Claude Code**：

```bash
claude mcp add --transport http inkcraft http://127.0.0.1:8765/mcp
```

**支持填写地址的软件**（如 Cursor 的 `mcp.json`）：

```json
{
  "mcpServers": {
    "inkcraft": { "url": "http://127.0.0.1:8765/mcp" }
  }
}
```

VS Code 的 `mcp.json` 中，外层键名为 `servers`，并需加上 `"type": "http"`。

**只支持启动命令的软件**（如 Claude Desktop 的 `claude_desktop_config.json`）：

```json
{
  "mcpServers": {
    "inkcraft": {
      "command": "/path/to/inkcraft/.venv/bin/python",
      "args": ["-m", "inkcraft.mcp_server"]
    }
  }
}
```

Windows 下 `command` 为 `D:\\inkcraft\\.venv\\Scripts\\python.exe`（换成你的安装目录）；从旧版升级后，须先重新运行 `安装Windows环境.bat`。
这个命令只负责转接，仍需先启动墨迹工坊。端口不是 8765 时，在 `args` 末尾加上 `"--url", "http://127.0.0.1:端口"`。

## 2. 使用

连接后直接向 AI 提要求，例如：

> 把 `/home/me/作业.docx` 用 A5 纸、7 毫米字高排成手写稿，检查有没有缺字，然后送到工作台。

工作台顶部会出现「AI 助手送来排版」提示。点击「打开核对」，载入文稿、版式与预览，确认后按平时的步骤设 0 点、外框试跑并开始书写。
书写进行中不能打开新的排版。

## 3. 工具

| 工具 | 作用 |
| --- | --- |
| `list_documents`、`read_document` | 列出文稿、读取内容 |
| `create_document`、`update_document` | 新建文稿、替换文稿内容 |
| `import_document` | 导入本机的 `.docx` / `.pdf` / `.txt` / `.md` 文件 |
| `list_writers`、`list_presets` | 列出书写者与版式预设 |
| `compose_layout`、`wait_for_task` | 排版（书写者、版式、纸张、字高、行距、工整程度），返回页数、预计时间与缺字 |
| `preview_page` | 返回一页手写效果图（不含底稿） |
| `send_to_workbench` | 送到工作台，等你核对 |
| `get_machine_status` | 写字机状态与书写进度 |
| `pause_writing`、`emergency_stop` | 暂停、急停；续写与解锁只能在工作台中操作 |

## 4. 安全

- 只接受本机地址的连接，其他网站的请求会被拒绝。
- AI 能读取和修改墨迹工坊里的文稿，也能按路径导入本机的上述四类文件；文稿内容会发送给你所用的 AI 服务。
- 用 `--host` 监听其他地址时，MCP 不提供 `import_document`。
- 不需要时，用启动参数 `--no-mcp` 或环境变量 `INKCRAFT_MCP=0` 关闭。

# Connecting an AI assistant (MCP)

English | [简体中文](../mcp.md)

InkCraft has a built-in [MCP](https://modelcontextprotocol.io) service. Once connected, AI assistants that support MCP, such as Claude, Cursor and VS Code,
can create or import documents for you, lay them out, check the result and send the finished layout to the workbench.

The AI **cannot** start writing and cannot move the machine. You check the layout in the workbench and click 「开始书写」 (Start writing) yourself. The AI can pause and emergency-stop.

## 1. Connecting

Start InkCraft first and keep it running. The MCP address is `http://127.0.0.1:8765/mcp`; if 「设置 → AI」 (Settings → AI) shows a different one, use that.

**Claude Code**:

```bash
claude mcp add --transport http inkcraft http://127.0.0.1:8765/mcp
```

**Software where you enter an address** (such as `mcp.json` in Cursor):

```json
{
  "mcpServers": {
    "inkcraft": { "url": "http://127.0.0.1:8765/mcp" }
  }
}
```

In the `mcp.json` of VS Code, the outer key is `servers`, and you also need to add `"type": "http"`.

**Software that only supports a start command** (such as `claude_desktop_config.json` in Claude Desktop):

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

On Windows, `command` is `D:\\inkcraft\\.venv\\Scripts\\python.exe` (use your own installation directory). After upgrading from an old version, run `安装Windows环境.bat` again first.
This command only relays requests, so InkCraft still has to be running. If the port is not 8765, add `"--url", "http://127.0.0.1:<port>"` to the end of `args`.

## 2. Using it

Once connected, just tell the AI what you want. For example:

> Lay out `/home/me/homework.docx` as handwriting on A5 paper with 7 mm characters, check for missing characters, then send it to the workbench.

The notice 「AI 助手送来排版」 (Layout from the AI assistant) appears at the top of the workbench. Click 「打开核对」 (Open and check) to load the document, page style and preview. When you are satisfied, set the zero point, run a frame check and start writing as usual.
You cannot open a new layout while writing is in progress.

## 3. Tools

| Tool | Purpose |
| --- | --- |
| `list_documents`, `read_document` | List documents, read their contents |
| `create_document`, `update_document` | Create a document, replace the contents of a document |
| `import_document` | Import a `.docx` / `.pdf` / `.txt` / `.md` file from this computer |
| `list_writers`, `list_presets` | List the writers and page style presets |
| `compose_layout`, `wait_for_task` | Lay out a document (writer, page style, paper, character height, line spacing, neatness); returns the number of pages, estimated time and missing characters |
| `preview_page` | Return an image of one handwritten page (without the background) |
| `send_to_workbench` | Send the layout to the workbench for you to check |
| `get_machine_status` | Machine state and writing progress |
| `pause_writing`, `emergency_stop` | Pause, emergency stop; resuming and unlocking are possible only in the workbench |

## 4. Security

- Only connections from local addresses are accepted. Requests from other websites are rejected.
- The AI can read and change the documents in InkCraft, and can import the four file types above from this computer by path. The contents of documents are sent to the AI service you use.
- When you listen on another address with `--host`, `import_document` is not available over MCP.
- If you do not need MCP, turn it off with the startup option `--no-mcp` or the environment variable `INKCRAFT_MCP=0`.

# AI writing

English | [简体中文](../ai_writing.md)

Draft and edit documents in the workbench with your own model service. The feature is off by default. InkCraft does not provide a model, and comes with no account or key.

> If you want an external AI assistant such as Claude Code or Cursor to operate InkCraft, see [Connecting an AI assistant](mcp.md). That is a separate feature and needs no setup here.

## 1. Setup

1. Open 「设置 → AI → AI 写作设置」 (Settings → AI → AI writing settings), or click 「AI 写作」 (AI writing, `Alt+A`) in the document editor and then 「去设置」 (Go to settings).
2. Choose a provider. If yours is not in the list, choose 「其他：OpenAI 兼容接口」 (Other: OpenAI-compatible API) or 「其他：Anthropic Messages 接口」 (Other: Anthropic Messages API) and enter the API address.
3. Enter the model name and key. Write the model name as in the provider's documentation; InkCraft does not choose a model for you.
4. Click 「保存设置」 (Save settings), check the address that data will be sent to, tick the confirmation and click 「确认并启用」 (Confirm and turn on).

| API | What to enter as the address | Actual request |
| --- | --- | --- |
| OpenAI-compatible | Up to and including the version, such as `/v1`; for example `https://provider-address/v1` | `/chat/completions` is appended |
| Anthropic Messages | Only the domain, for example `https://provider-address` | `/v1/messages` is appended |

- A remote address must use `https`. Only local addresses (`localhost`, `127.0.0.1`, `[::1]`) can use `http`, for example Ollama on your computer.
- An OpenAI-compatible service on your computer does not need a key.
- The preset 「阿里云百炼（北京）」 (Alibaba Cloud Model Studio, Beijing) uses the general domain. If the console gave you an address specific to your workspace, enter that instead.
- 「最长输出」 (Maximum output) is 8192 tokens by default, including the model's thinking. Raise it if results are cut off.

When you change the provider or API address, the old key is deleted, and you have to enter a key and confirm again. Changing only the model name does not require this. Click 「停用 AI 写作」 (Turn off AI writing) to withdraw your confirmation, or 「清除密钥」 (Clear key) to delete the key.

## 2. Using it

1. Open 「AI 写作」 (AI writing) in the document editor. The editor switches to Markdown mode.
2. Choose what to do, add instructions if needed, and click 「生成」 (Generate, `Ctrl+Enter`).
3. The result first appears in the panel, and the document is not changed automatically. Check it, then choose to replace, insert, save as a new document, copy or discard.

| Action | What is sent | How you can apply the result |
| --- | --- | --- |
| Draft | Only your instructions | Insert after the paragraph with the cursor, or save as a new document |
| Rewrite, polish, expand, shorten, fix typos, custom | The selected text, or the whole document if nothing is selected, and your instructions | Replace the original, or insert after it |
| Continue | The selected text, or up to 4000 characters before the cursor if nothing is selected, and your instructions | Append after the original |

- You can click 「停止」 (Stop) at any time while generating. InkCraft disconnects from the provider immediately, and the text received so far stays in the panel.
- After you apply a result, the document is saved and laid out again. Click 「撤销上次应用」 (Undo last apply) to go back to how it was before, including changes that had not been saved. You can undo up to the last 10, but not after refreshing the page.
- You can keep editing while text is being generated. If you change the text that is being processed, the result cannot replace it directly, so that it does not end up in the wrong place.
- The model is asked to use only headings, paragraphs, lists, formulas and tables, but may not always comply. Check the layout after applying a result.

## 3. Where data goes, and cost

- Each time you click 「生成」 (Generate), InkCraft sends the content listed in the table above, together with fixed formatting instructions, directly to the provider shown in the panel. It does not send the document title, file names, image contents, handwriting or machine information, and nothing passes through another server. If you use a system proxy, the connection goes through that proxy.
- The provider's terms determine how it stores and uses this content. If a document contains other people's private information or confidential content, first make sure that you may send it.
- The provider charges your account. InkCraft never generates by itself and does not retry failed requests. The only exception is when the provider rejects the name of the output length parameter; the request is then sent once more with a different name. Text generated before you stop is usually still charged.

## 4. Where the key is stored

- The key is stored in plain text in `ai_key.json` in the data directory, and the other settings in `ai_settings.json`. The data directory is `data/` in the program directory by default and can be changed with `--data-dir`; see [Installation and startup](getting_started.md#startup-options).
- On Linux and macOS, only the current account can read and write these two files. On Windows no separate permissions are set, and those of the data directory apply. If several people use the computer, put the data directory in your own user folder.
- A saved key is never shown again; the API returns only whether one is set. The key, documents and instructions are not written to logs, diagnostic information or browser storage.
- The browser may ask whether to save the password. We recommend not saving it.
- Clear the key before you back up or share the data directory.

## 5. Limits

- At most 20000 characters of the document and 2000 characters of instructions can be sent at once. For longer documents, select one part at a time.
- AI writing works only on the computer that runs InkCraft, not on pages opened by other devices on the local network.
- At most 2 requests run at the same time. A request stops if no data arrives for 180 seconds, or if it takes longer than 15 minutes in total.
- The model only processes text. It cannot start writing, move the machine or call any tools.
- The model can make mistakes, especially with data, formulas and quotations. Check the text before writing it.

## 6. Troubleshooting

| Message | What to do |
| --- | --- |
| The key is invalid or lacks permission | Copy and enter the key again; make sure that it belongs to the chosen provider and can use the model |
| Insufficient balance | Add credit or change the spending limit at the provider |
| Too many requests | Wait a while and try again, or raise the limit at the provider |
| The model does not exist | Check the model name and API address against the provider's documentation |
| Cannot reach the provider | Check the network, proxy and API address; for a service on your computer, make sure it is running |
| The provider asks to redirect to another address | The API address is wrong. InkCraft does not follow redirects, so that the key is not taken elsewhere |
| No text was returned | A thinking model may have used up the output length; raise 「最长输出」 (Maximum output) and try again |

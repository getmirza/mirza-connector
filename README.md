# Mirza Connector

MCP server (Streamable HTTP) that lets Claude, ChatGPT and any MCP agent use Mirza:
voice to text, OCR and text to speech. Usage is billed to the user's own Mirza account.

Endpoint: `https://getmirza.ir/mcp`

## Tools

| Tool | Purpose |
|------|---------|
| `transcribe_audio` | Audio/video URL or base64 → text; optional `model` and `language` |
| `list_speech_models` | The speech models with their languages and price |
| `ocr_document` | Image/PDF URL or base64 → Markdown |
| `get_result` | Fetch a long transcribe/OCR result by task id |
| `text_to_speech` | Text → temporary MP3 download link (valid 1 h) |

Chat apps cannot pass attached files to MCP tools, so tools take a public URL or base64.

## Auth

OAuth 2.1 with PKCE. The connector is a protected resource (RFC 9728,
`/.well-known/oauth-protected-resource/mcp`) pointing at USSO, which supports
open public-client registration (RFC 7591, `POST /api/sso/v1/oauth/register`) and
RFC 8414 metadata. The user signs in to Mirza and approves access; the access token
is forwarded unchanged to `ai-toolkit`, which authorises and bills that user.

## Run

Part of the root compose (`mirza-connector` service, profile `bot`). Copy `sample.env` to `.env`.

```bash
cd app && uv sync && uv run pytest
```

## Add to an agent

- Claude: Settings → Connectors → Add custom connector → `https://getmirza.ir/mcp`
- ChatGPT: Settings → Apps → Create → MCP server URL `https://getmirza.ir/mcp`
- Claude Code: `claude mcp add --transport http mirza https://getmirza.ir/mcp`

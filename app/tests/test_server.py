"""End-to-end MCP tests over the real ASGI app with a stub verifier."""

from contextlib import asynccontextmanager

import httpx
from mcp.server.auth.provider import AccessToken

from connector.config import Settings
from connector.files import TtlFileStore
from connector.server import create_app
from connector.toolkit import TaskOutcome, ToolkitError

SETTINGS = Settings(
    public_base_url="https://example.test",
    mcp_path="/mcp",
    usso_base_url="https://sso.example.test",
    ai_toolkit_base_url="http://toolkit/api/ai/v1",
    file_ttl_seconds=3600,
    file_max_bytes=1000,
    file_store_max_bytes=5000,
    task_wait_seconds=1,
)
HEADERS = {
    "Authorization": "Bearer good",
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


class StubVerifier:
    async def verify_token(self, token: str) -> AccessToken | None:
        if token != "good":
            return None
        return AccessToken(token=token, client_id="c", scopes=[], expires_at=None)


class StubToolkit:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.fail: ToolkitError | None = None
        self.text: str | None = "نتیجه"

    async def run_task(self, kind, payload, token):
        self.calls.append((kind, payload, token))
        if self.fail:
            raise self.fail
        status = "completed" if self.text else "processing"
        return TaskOutcome("task-1", status, self.text)

    async def result(self, kind, task_id, token):
        self.calls.append(("result", kind, task_id, token))
        return self.text

    async def speech_models(self, token):
        self.calls.append(("models", token))
        return [{"id": "mirza-stt-tiny", "supported_languages": ["tr"]}]

    async def speech(self, text, voice, token):
        self.calls.append(("speech", text, voice, token))
        return b"MP3DATA"


@asynccontextmanager
async def running():
    toolkit = StubToolkit()
    store = TtlFileStore(ttl=3600, max_file=1000, max_total=5000)
    app = create_app(SETTINGS, verifier=StubVerifier(), toolkit=toolkit, store=store)
    async with app.router.lifespan_context(app):
        yield app, toolkit


def _client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://example.test"
    )


async def _rpc(app, method, params=None, headers=HEADERS):
    async with _client(app) as client:
        return await client.post(
            "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        )


async def _call(app, name, arguments):
    response = await _rpc(app, "tools/call", {"name": name, "arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()["result"]


async def test_bad_token_gets_401_with_discovery_pointer() -> None:
    async with running() as (app, _):
        bad = {**HEADERS, "Authorization": "Bearer bad"}
        response = await _rpc(app, "tools/list", headers=bad)
    assert response.status_code == 401
    assert "oauth-protected-resource" in response.headers["www-authenticate"]


async def test_missing_token_gets_401() -> None:
    async with running() as (app, _):
        no_auth = {k: v for k, v in HEADERS.items() if k != "Authorization"}
        response = await _rpc(app, "tools/list", headers=no_auth)
    assert response.status_code == 401


async def test_protected_resource_metadata_points_to_usso() -> None:
    async with running() as (app, _), _client(app) as client:
        response = await client.get("/.well-known/oauth-protected-resource/mcp")
    body = response.json()
    assert body["resource"] == "https://example.test/mcp"
    assert body["authorization_servers"] == [SETTINGS.usso_base_url]


async def test_lists_the_tools() -> None:
    async with running() as (app, _):
        response = await _rpc(app, "tools/list")
    names = {t["name"] for t in response.json()["result"]["tools"]}
    assert names == {
        "transcribe_audio",
        "list_speech_models",
        "ocr_document",
        "get_result",
        "text_to_speech",
    }


async def test_transcribe_forwards_user_token() -> None:
    async with running() as (app, toolkit):
        result = await _call(app, "transcribe_audio", {"audio_url": "https://x/a.mp3"})
    assert result["content"][0]["text"] == "نتیجه"
    assert toolkit.calls[0] == ("transcribes", {"file_url": "https://x/a.mp3"}, "good")


async def test_transcribe_passes_the_model_and_language() -> None:
    async with running() as (app, toolkit):
        listed = await _call(app, "list_speech_models", {})
        await _call(
            app,
            "transcribe_audio",
            {"audio_url": "https://x/a.mp3", "model": "mirza-stt-tiny", "language": "tr"},
        )
    assert "mirza-stt-tiny" in listed["content"][0]["text"]
    assert toolkit.calls[1][1] == {
        "file_url": "https://x/a.mp3",
        "model": "mirza-stt-tiny",
        "language": "tr",
    }


async def test_ocr_passes_instruction() -> None:
    async with running() as (app, toolkit):
        await _call(
            app, "ocr_document", {"file_url": "https://x/a.png", "instruction": "جدول"}
        )
    assert toolkit.calls[0][1] == {
        "file_url": "https://x/a.png",
        "ocr_instruction": "جدول",
    }


async def test_pending_task_tells_agent_how_to_continue() -> None:
    async with running() as (app, toolkit):
        toolkit.text = None
        result = await _call(app, "transcribe_audio", {"audio_url": "https://x/a.mp3"})
    text = result["content"][0]["text"]
    assert "get_result" in text and "task-1" in text


async def test_toolkit_error_becomes_tool_error() -> None:
    async with running() as (app, toolkit):
        toolkit.fail = ToolkitError("Not enough Mirza credit.")
        result = await _call(app, "transcribe_audio", {"audio_url": "https://x/a.mp3"})
    assert result["isError"] is True and "credit" in result["content"][0]["text"]


async def test_input_needs_exactly_one_source() -> None:
    async with running() as (app, _):
        result = await _call(app, "transcribe_audio", {})
    assert result["isError"] is True


async def test_tts_returns_a_working_temporary_link() -> None:
    async with running() as (app, toolkit):
        result = await _call(app, "text_to_speech", {"text": "سلام"})
        text = result["content"][0]["text"]
        prefix = "https://example.test/mcp-files/"
        url = next(w for w in text.split() if w.startswith(prefix))
        async with _client(app) as client:
            download = await client.get(url.removeprefix("https://example.test"))
            missing = await client.get("/mcp-files/nope")
    assert download.content == b"MP3DATA"
    assert download.headers["content-type"] == "audio/mpeg"
    assert missing.status_code == 404
    assert toolkit.calls[0] == ("speech", "سلام", None, "good")


async def test_health() -> None:
    async with running() as (app, _), _client(app) as client:
        assert (await client.get("/health")).json() == {"status": "ok"}

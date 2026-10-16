"""MCP ingress -> ai-toolkit call keeps one trace ID and the user's own token."""

import httpx

from connector.config import Settings
from connector.files import TtlFileStore
from connector.server import create_app
from connector.toolkit import ToolkitClient

SETTINGS = Settings(
    public_base_url="https://example.test",
    mcp_path="/mcp",
    usso_base_url="https://sso.example.test",
    ai_toolkit_base_url="http://ai-toolkit:8000/api/ai/v1",
    file_ttl_seconds=3600,
    file_max_bytes=1000,
    file_store_max_bytes=5000,
    task_wait_seconds=1,
)
INBOUND = "0192f3a4-5b6c-7d8e-9f01-23456789eeee"
HEADERS = {
    "Authorization": "Bearer good",
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


class Verifier:
    async def verify_token(self, token: str):
        from mcp.server.auth.provider import AccessToken

        return AccessToken(token=token, client_id="c", scopes=[], expires_at=None)


async def test_tool_call_forwards_trace_and_user_token_to_toolkit() -> None:
    sent: list[httpx.Request] = []

    def toolkit(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        if request.method == "POST":
            return httpx.Response(201, json={"uid": "task-1"})
        return httpx.Response(200, json={"task_status": "completed", "result": "متن"})

    http = httpx.AsyncClient(transport=httpx.MockTransport(toolkit))
    client = ToolkitClient(SETTINGS.ai_toolkit_base_url, http, wait_seconds=1)
    app = create_app(
        SETTINGS, verifier=Verifier(), toolkit=client, store=TtlFileStore(ttl=60, max_file=10, max_total=100)
    )
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://example.test"
    ) as caller:
        response = await caller.post(
            "/mcp",
            headers={**HEADERS, "X-Trace-ID": INBOUND},
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "transcribe_audio", "arguments": {"audio_url": "https://files.example/a.mp3"}},
            },
        )
    assert response.status_code == 200, response.text
    assert response.headers["X-Trace-ID"] == INBOUND
    assert {r.headers["X-Trace-ID"] for r in sent} == {INBOUND}
    assert {r.headers["Authorization"] for r in sent} == {"Bearer good"}

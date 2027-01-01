"""Unit tests: file store, base64 helper and the ai-toolkit client."""

import httpx
import pytest
import respx

from connector.files import FileTooLargeError, TtlFileStore
from connector.toolkit import ToolkitClient, ToolkitError, file_url_from

BASE = "http://ai-toolkit:8000/api/ai/v1"


def test_store_returns_data_until_expiry() -> None:
    store = TtlFileStore(ttl=10, max_file=100, max_total=1000)
    token = store.put(b"abc", "audio/mpeg", now=0)
    assert store.get(token, now=5).data == b"abc"
    assert store.get(token, now=11) is None
    assert store.get("unknown") is None


def test_store_rejects_oversized_file_and_evicts_oldest() -> None:
    store = TtlFileStore(ttl=100, max_file=10, max_total=15)
    with pytest.raises(FileTooLargeError):
        store.put(b"x" * 11, "a/b")
    first = store.put(b"x" * 8, "a/b", now=0)
    second = store.put(b"y" * 8, "a/b", now=1)
    assert store.get(first, now=2) is None
    assert store.get(second, now=2) is not None


def test_tokens_are_unguessable() -> None:
    store = TtlFileStore(ttl=10, max_file=10, max_total=100)
    assert len({store.put(b"a", "a/b") for _ in range(20)}) == 20


def test_file_url_requires_exactly_one_source() -> None:
    with pytest.raises(ToolkitError):
        file_url_from(None, None, "audio/mpeg")
    with pytest.raises(ToolkitError):
        file_url_from("https://x/y.mp3", "AAAA", "audio/mpeg")


def test_file_url_wraps_base64_and_validates() -> None:
    assert file_url_from(None, "aGk=", "audio/mpeg") == "data:audio/mpeg;base64,aGk="
    assert file_url_from(None, "data:audio/wav;base64,aGk=", "x/y").startswith("data:")
    with pytest.raises(ToolkitError):
        file_url_from(None, "not base64!!", "audio/mpeg")


def _client(wait: int = 5, clock=None) -> ToolkitClient:
    ticks = iter(range(0, 1000, 10))
    return ToolkitClient(
        BASE,
        httpx.AsyncClient(),
        wait_seconds=wait,
        poll_seconds=0,
        clock=clock or (lambda: next(ticks)),
    )


@respx.mock
async def test_run_task_forwards_user_token_and_returns_text() -> None:
    create = respx.post(f"{BASE}/transcribes").respond(201, json={"uid": "t1"})
    respx.get(f"{BASE}/transcribes/t1").respond(200, json={"task_status": "completed"})
    respx.get(f"{BASE}/transcribes/t1/result").respond(200, text="سلام")
    outcome = await _client().run_task("transcribes", {"file_url": "u"}, "user-jwt")
    assert outcome.text == "سلام"
    assert create.calls[0].request.headers["authorization"] == "Bearer user-jwt"


@respx.mock
async def test_run_task_returns_task_id_when_budget_exhausted() -> None:
    respx.post(f"{BASE}/ocrs").respond(201, json={"uid": "o1"})
    respx.get(f"{BASE}/ocrs/o1").respond(200, json={"task_status": "processing"})
    outcome = await _client(wait=5).run_task("ocrs", {"file_url": "u"}, "jwt")
    assert outcome.text is None and outcome.task_id == "o1"


@respx.mock
@pytest.mark.parametrize(
    ("status", "needle"),
    [(402, "credit"), (401, "Reconnect"), (403, "Reconnect"), (500, "500")],
)
async def test_http_errors_are_user_presentable(status: int, needle: str) -> None:
    respx.post(f"{BASE}/ocrs").respond(status)
    with pytest.raises(ToolkitError, match=needle):
        await _client().run_task("ocrs", {"file_url": "u"}, "jwt")


@respx.mock
async def test_failed_task_raises() -> None:
    respx.get(f"{BASE}/ocrs/o1").respond(200, json={"task_status": "error"})
    with pytest.raises(ToolkitError):
        await _client().result("ocrs", "o1", "jwt")


@respx.mock
async def test_an_unsupported_language_says_where_the_list_is() -> None:
    respx.get(f"{BASE}/transcribes/t1").respond(
        200, json={"task_status": "error", "failure_code": "unsupported_language"}
    )
    with pytest.raises(ToolkitError, match="list_speech_models"):
        await _client().result("transcribes", "t1", "jwt")


@respx.mock
async def test_speech_returns_audio_bytes() -> None:
    route = respx.post(f"{BASE}/openai/v1/audio/speech").respond(200, content=b"MP3")
    assert await _client().speech("hi", "Zephyr", "jwt") == b"MP3"
    sent = route.calls[0].request
    assert b'"Zephyr"' in sent.content and sent.headers["authorization"] == "Bearer jwt"

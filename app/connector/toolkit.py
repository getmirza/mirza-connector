"""Thin client for the ai-toolkit API, acting as the connected user."""

import asyncio
import base64
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

_DONE = {"completed", "done"}
_FAILED = {"error"}
_POLL_SECONDS = 2.0


class ToolkitError(Exception):
    """A user-presentable failure from ai-toolkit."""


@dataclass
class TaskOutcome:
    """Result of a transcribe/OCR task."""

    task_id: str
    status: str
    text: str | None


def file_url_from(url: str | None, base64_data: str | None, mime_type: str) -> str:
    """Build the ai-toolkit ``file_url`` from a URL or inline base64 content."""
    if bool(url) == bool(base64_data):
        raise ToolkitError("Provide exactly one of a file URL or base64 content.")
    if url:
        return url
    data = (base64_data or "").strip()
    if data.startswith("data:"):
        return data
    try:
        base64.b64decode(data, validate=True)
    except ValueError as exc:
        raise ToolkitError("Content is not valid base64.") from exc
    return f"data:{mime_type};base64,{data}"


class ToolkitClient:
    """Calls ai-toolkit with the end user's own bearer token."""

    def __init__(
        self,
        base_url: str,
        http: httpx.AsyncClient,
        *,
        wait_seconds: int,
        poll_seconds: float = _POLL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Bind the API base URL, an HTTP client and the blocking wait budget."""
        self._base = base_url
        self._http = http
        self._wait = wait_seconds
        self._poll = poll_seconds
        self._clock = clock

    @staticmethod
    def _headers(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    @staticmethod
    def _raise_for(response: httpx.Response) -> None:
        if response.status_code == 402:
            raise ToolkitError("Not enough Mirza credit. Top up at getmirza.ir.")
        if response.status_code in (401, 403):
            raise ToolkitError("Mirza rejected this session. Reconnect the connector.")
        if response.status_code >= 400:
            raise ToolkitError(f"Mirza returned an error ({response.status_code}).")

    async def run_task(self, kind: str, payload: dict, token: str) -> TaskOutcome:
        """Create a task, wait up to the budget, and return its text if done."""
        created = await self._http.post(
            f"{self._base}/{kind}", json=payload, headers=self._headers(token)
        )
        self._raise_for(created)
        task_id = created.json()["uid"]
        deadline = self._clock() + self._wait
        while True:
            text = await self.result(kind, task_id, token)
            if text is not None:
                return TaskOutcome(task_id, "completed", text)
            if self._clock() >= deadline:
                return TaskOutcome(task_id, "processing", None)
            await asyncio.sleep(self._poll)

    async def result(self, kind: str, task_id: str, token: str) -> str | None:
        """Fetch the finished text, or None while the task is still running."""
        response = await self._http.get(
            f"{self._base}/{kind}/{task_id}", headers=self._headers(token)
        )
        self._raise_for(response)
        task = response.json()
        status = str(task.get("task_status", ""))
        if status in _FAILED and task.get("failure_code") == "unsupported_language":
            raise ToolkitError(
                "This model does not know the language of this file. Pick a language "
                "or model from list_speech_models."
            )
        if status in _FAILED:
            raise ToolkitError("Mirza could not process this file.")
        if status not in _DONE:
            return None
        text = await self._http.get(
            f"{self._base}/{kind}/{task_id}/result", headers=self._headers(token)
        )
        self._raise_for(text)
        return text.text

    async def speech_models(self, token: str) -> list[dict[str, object]]:
        """Mirza's own speech-to-text models, as the model list describes them."""
        response = await self._http.get(
            f"{self._base}/openai/v1/models",
            params={"capability": "transcription", "provider": "mirza"},
            headers=self._headers(token),
        )
        self._raise_for(response)
        fields = ("id", "description", "supported_languages", "pricing")
        return [
            {name: row[name] for name in fields if row.get(name)}
            for row in response.json()["data"]
        ]

    async def speech(self, text: str, voice: str | None, token: str) -> bytes:
        """Synthesise speech through the OpenAI-compatible endpoint (mp3)."""
        body: dict[str, object] = {"input": text, "response_format": "mp3"}
        if voice:
            body["voice"] = voice
        response = await self._http.post(
            f"{self._base}/openai/v1/audio/speech",
            json=body,
            headers=self._headers(token),
            timeout=120,
        )
        self._raise_for(response)
        return response.content

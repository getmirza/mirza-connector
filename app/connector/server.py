"""MCP server exposing Mirza speech-to-text, OCR and text-to-speech."""

import json
from typing import Annotated, Literal

import httpx
from korsi_plugin import KorsiPlugin
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import AnyHttpUrl, Field
from pydantic_core import Url
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from connector.auth import UssoTokenVerifier
from connector.config import Settings
from connector.files import FileTooLargeError, TtlFileStore
from connector.korsi.routes import lifecycle_endpoint
from connector.korsi.store import SqliteInstallationStore
from connector.toolkit import ToolkitClient, ToolkitError, file_url_from
from connector.tracing import install_tracing

_INSTRUCTIONS = (
    "Mirza converts Persian and multilingual audio to text, extracts text "
    "from images and PDFs (OCR), and turns text into speech. Chat apps cannot "
    "hand over attached files, so pass a public file URL, or the file's base64 "
    "content. Usage is billed to the user's own Mirza account."
)

_KIND = Literal["transcribe", "ocr"]
_PATH = {"transcribe": "transcribes", "ocr": "ocrs"}


def _token() -> str:
    access = get_access_token()
    if access is None:
        raise ToolkitError("Sign in to Mirza to use this connector.")
    return access.token


def _pending(kind: str, task_id: str) -> str:
    return (
        f"Still processing. Call get_result with kind='{kind}' and "
        f"task_id='{task_id}' in a minute."
    )


def create_app(
    settings: Settings | None = None,
    *,
    verifier: TokenVerifier | None = None,
    toolkit: ToolkitClient | None = None,
    store: TtlFileStore | None = None,
    korsi: KorsiPlugin | None = None,
) -> Starlette:
    """Build the ASGI app (auth, tools, health and TTS download routes)."""
    cfg = settings or Settings.from_env()
    verifier = verifier or UssoTokenVerifier(cfg.usso_base_url, cfg.mcp_url)
    toolkit = toolkit or ToolkitClient(
        cfg.ai_toolkit_base_url,
        httpx.AsyncClient(timeout=60),
        wait_seconds=cfg.task_wait_seconds,
    )
    store = store or TtlFileStore(
        ttl=cfg.file_ttl_seconds,
        max_file=cfg.file_max_bytes,
        max_total=cfg.file_store_max_bytes,
    )

    mcp = FastMCP(
        "Mirza",
        instructions=_INSTRUCTIONS,
        token_verifier=verifier,
        auth=AuthSettings(
            # Preserve the canonical issuer exactly: a root URL's added slash
            # would differ from USSO discovery and its signed JWT issuer.
            issuer_url=AnyHttpUrl(Url(cfg.usso_base_url, preserve_empty_path=True)),
            resource_server_url=AnyHttpUrl(cfg.mcp_url),
            # UssoTokenVerifier already requires the connector URL in ``aud``
            # (USSO may list several audiences, which the SDK check does not).
            validate_token_resource=False,
        ),
        streamable_http_path=cfg.mcp_path,
        stateless_http=True,
        json_response=True,
        # Served behind Traefik on the public host; Host is already validated there.
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        ),
    )

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_: Request) -> Response:
        return JSONResponse({"status": "ok"})

    @mcp.custom_route(cfg.files_prefix + "/{token}", methods=["GET"])
    async def download(request: Request) -> Response:
        item = store.get(request.path_params["token"])
        if item is None:
            return Response("Link expired or unknown.", status_code=404)
        return Response(
            item.data,
            media_type=item.content_type,
            headers={
                "Content-Disposition": 'inline; filename="mirza-speech.mp3"',
                "Cache-Control": "private, no-store",
            },
        )

    billed = ToolAnnotations(readOnlyHint=False, destructiveHint=False)

    @mcp.tool(annotations=billed)
    async def transcribe_audio(
        audio_url: Annotated[
            str | None, Field(description="Public URL of an audio/video file.")
        ] = None,
        audio_base64: Annotated[
            str | None, Field(description="Base64 content of the audio file.")
        ] = None,
        mime_type: Annotated[
            str, Field(description="MIME type when using base64, e.g. audio/mpeg.")
        ] = "audio/mpeg",
        model: Annotated[
            str | None,
            Field(
                description="Model id from list_speech_models. Left out: the "
                "standard model, which knows all languages."
            ),
        ] = None,
        language: Annotated[
            str | None,
            Field(
                description="Spoken language code (ar, tr, de, ...), one of the "
                "supported_languages of mirza-stt-tiny. Other models find the "
                "language themselves and ignore it."
            ),
        ] = None,
    ) -> str:
        """Convert speech in an audio or video file to text (voice to text)."""
        payload: dict[str, object] = {
            "file_url": file_url_from(audio_url, audio_base64, mime_type)
        }
        if model:
            payload["model"] = model
        if language:
            payload["language"] = language
        try:
            outcome = await toolkit.run_task(_PATH["transcribe"], payload, _token())
        except ToolkitError as exc:
            raise ValueError(str(exc)) from exc
        return outcome.text or _pending("transcribe", outcome.task_id)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    async def list_speech_models() -> str:
        """List the speech-to-text models: languages, price per minute, what each is for."""
        try:
            models = await toolkit.speech_models(_token())
        except ToolkitError as exc:
            raise ValueError(str(exc)) from exc
        return json.dumps(models, ensure_ascii=False)

    @mcp.tool(annotations=billed)
    async def ocr_document(
        file_url: Annotated[
            str | None, Field(description="Public URL of an image or PDF.")
        ] = None,
        file_base64: Annotated[
            str | None, Field(description="Base64 content of the image or PDF.")
        ] = None,
        mime_type: Annotated[
            str, Field(description="MIME type when using base64, e.g. image/png.")
        ] = "image/png",
        instruction: Annotated[
            str | None, Field(description="Optional extraction guidance.")
        ] = None,
    ) -> str:
        """Extract text from an image or PDF as Markdown (OCR, Persian-friendly)."""
        payload: dict[str, object] = {
            "file_url": file_url_from(file_url, file_base64, mime_type)
        }
        if instruction:
            payload["ocr_instruction"] = instruction
        try:
            outcome = await toolkit.run_task(_PATH["ocr"], payload, _token())
        except ToolkitError as exc:
            raise ValueError(str(exc)) from exc
        return outcome.text or _pending("ocr", outcome.task_id)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
    async def get_result(kind: _KIND, task_id: str) -> str:
        """Fetch the result of a long transcribe or OCR task started earlier."""
        try:
            text = await toolkit.result(_PATH[kind], task_id, _token())
        except ToolkitError as exc:
            raise ValueError(str(exc)) from exc
        return text if text is not None else _pending(kind, task_id)

    @mcp.tool(annotations=billed)
    async def text_to_speech(
        text: Annotated[str, Field(min_length=1, max_length=5000)],
        voice: Annotated[str | None, Field(description="Optional voice name.")] = None,
    ) -> str:
        """Turn text into spoken audio; returns a temporary MP3 download link."""
        try:
            audio = await toolkit.speech(text, voice, _token())
            token = store.put(audio, "audio/mpeg")
        except ToolkitError as exc:
            raise ValueError(str(exc)) from exc
        except FileTooLargeError as exc:
            raise ValueError("Generated audio is too large; use shorter text.") from exc
        minutes = cfg.file_ttl_seconds // 60
        return (
            f"MP3 ready: {cfg.public_base_url}{cfg.files_prefix}/{token} "
            f"(link valid for {minutes} minutes)."
        )

    if korsi is None and cfg.korsi_store_key:
        korsi = KorsiPlugin(
            SqliteInstallationStore(cfg.korsi_db_path, cfg.korsi_store_key),
            trusted_api_bases=cfg.korsi_trusted_api_bases,
        )
    if korsi is not None:
        mcp.custom_route(cfg.korsi_prefix + "/korsi/lifecycle", methods=["POST"])(
            lifecycle_endpoint(korsi)
        )

    app = mcp.streamable_http_app()
    install_tracing(app)
    return app

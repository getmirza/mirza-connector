"""Korsi plugin lifecycle over the real ASGI app, with a fake Korsi plane."""

import json
import sqlite3
import uuid

import httpx
import pytest
from cryptography.fernet import Fernet
from korsi_plugin import KorsiPlugin, sign

from connector.korsi.store import SqliteInstallationStore
from connector.server import create_app
from tests.test_server import SETTINGS, StubToolkit, StubVerifier

INSTALLATION = uuid.UUID("11111111-1111-4111-8111-111111111111")
API_BASE = "https://acme.korsi.ai/plugin/v1"
TOKEN = "machine-token"
SECRET = "signing-secret"
PATH = "/korsi-plugin/korsi/lifecycle"


def fake_korsi(request: httpx.Request) -> httpx.Response:
    if request.headers.get("authorization") != f"Bearer {TOKEN}":
        return httpx.Response(401, json={"code": "auth.unauthenticated"})
    assert request.url.path == "/plugin/v1/installation"
    return httpx.Response(
        200,
        json={
            "installation_id": str(INSTALLATION),
            "authority": "installation",
            "user_id": None,
            "plugin_id": "ir.getmirza.mirza",
            "version": "0.1.0",
            "state": "active",
            "tenant_ref": "t-1",
            "scopes": ["files.read"],
            "settings": {},
            "locale": "fa",
            "timezone": "Asia/Tehran",
        },
    )


def installed(**overrides) -> bytes:
    payload = {
        "event": "installed",
        "installation_id": str(INSTALLATION),
        "plugin_id": "ir.getmirza.mirza",
        "version": "0.1.0",
        "plugin_api": "1.12",
        "api_base": API_BASE,
        "token": TOKEN,
        "token_expires_at": None,
        "signing_secret": SECRET,
        "scopes": ["files.read"],
        "settings": {},
        **overrides,
    }
    return json.dumps(payload).encode()


@pytest.fixture
def db(tmp_path):
    return tmp_path / "korsi.db"


@pytest.fixture
def store(db):
    return SqliteInstallationStore(db, Fernet.generate_key().decode())


@pytest.fixture
async def client(store):
    plugin = KorsiPlugin(
        store,
        trusted_api_bases=["https://*.korsi.ai/plugin/v1"],
        transport=httpx.MockTransport(fake_korsi),
    )
    app = create_app(
        SETTINGS, verifier=StubVerifier(), toolkit=StubToolkit(), korsi=plugin
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://t") as c:
        yield c


async def post(client, body: bytes, signature: str | None):
    headers = {"Content-Type": "application/json"}
    if signature:
        headers["Korsi-Signature"] = signature
    return await client.post(PATH, content=body, headers=headers)


async def test_installed_is_confirmed_and_kept_encrypted(client, store, db):
    body = installed()
    resp = await post(client, body, sign(SECRET, body))
    assert resp.status_code == 200
    assert resp.json() == {"status": "installed"}
    kept = await store.installation(INSTALLATION)
    assert kept.token == TOKEN and kept.signing_secret == SECRET
    raw = sqlite3.connect(db).execute("SELECT * FROM korsi_installation").fetchone()
    assert all(TOKEN.encode() not in bytes(c) for c in raw if isinstance(c, bytes))
    assert TOKEN not in str(raw) and SECRET not in str(raw)


async def test_bad_signature_is_refused_and_nothing_kept(client, store):
    body = installed()
    resp = await post(client, body, sign("wrong", body))
    assert resp.status_code == 401
    assert await store.installation(INSTALLATION) is None


async def test_untrusted_korsi_is_refused(client, store):
    body = installed(api_base="https://evil.example/plugin/v1")
    resp = await post(client, body, sign(SECRET, body))
    assert resp.status_code >= 400
    assert await store.installation(INSTALLATION) is None


async def test_token_korsi_refuses_is_not_kept(client, store):
    body = installed(token="stolen")
    resp = await post(client, body, sign(SECRET, body))
    assert resp.status_code >= 400
    assert await store.installation(INSTALLATION) is None


async def test_route_absent_without_korsi(tmp_path):
    app = create_app(SETTINGS, verifier=StubVerifier(), toolkit=StubToolkit())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://t") as c:
        resp = await c.post(PATH, content=b"{}")
    assert resp.status_code == 404

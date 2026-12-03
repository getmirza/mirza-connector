"""Korsi installations, kept in SQLite with the token and signing secret encrypted."""

import asyncio
import json
import sqlite3
import uuid
from pathlib import Path

from cryptography.fernet import Fernet
from korsi_plugin import Installation

_SCHEMA = """
CREATE TABLE IF NOT EXISTS korsi_installation (
    id TEXT PRIMARY KEY,
    plugin_id TEXT NOT NULL,
    version TEXT NOT NULL,
    api_base TEXT NOT NULL,
    token_enc BLOB NOT NULL,
    signing_secret_enc BLOB NOT NULL,
    scopes TEXT NOT NULL,
    settings TEXT NOT NULL
)
"""


class SqliteInstallationStore:
    """The SDK's ``InstallationStore``; secrets are sealed with Fernet at rest."""

    def __init__(self, path: Path | str, key: str) -> None:
        self._fernet = Fernet(key)
        self._path = str(path)
        with self._connect() as db:
            db.execute(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path)

    async def installation(self, installation_id: uuid.UUID) -> Installation | None:
        return await asyncio.to_thread(self._get, installation_id)

    async def save_installation(self, installation: Installation) -> None:
        await asyncio.to_thread(self._save, installation)

    async def remove_installation(self, installation_id: uuid.UUID) -> None:
        await asyncio.to_thread(self._remove, installation_id)

    def _get(self, installation_id: uuid.UUID) -> Installation | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT plugin_id, version, api_base, token_enc, signing_secret_enc,"
                " scopes, settings FROM korsi_installation WHERE id = ?",
                (str(installation_id),),
            ).fetchone()
        if row is None:
            return None
        plugin_id, version, api_base, token, secret, scopes, settings = row
        return Installation(
            id=installation_id,
            plugin_id=plugin_id,
            version=version,
            api_base=api_base,
            token=self._fernet.decrypt(token).decode(),
            signing_secret=self._fernet.decrypt(secret).decode(),
            scopes=tuple(json.loads(scopes)),
            settings=json.loads(settings),
        )

    def _save(self, inst: Installation) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO korsi_installation VALUES (?,?,?,?,?,?,?,?)",
                (
                    str(inst.id),
                    inst.plugin_id,
                    inst.version,
                    inst.api_base,
                    self._fernet.encrypt(inst.token.encode()),
                    self._fernet.encrypt(inst.signing_secret.encode()),
                    json.dumps(list(inst.scopes)),
                    json.dumps(inst.settings),
                ),
            )

    def _remove(self, installation_id: uuid.UUID) -> None:
        with self._connect() as db:
            db.execute(
                "DELETE FROM korsi_installation WHERE id = ?", (str(installation_id),)
            )

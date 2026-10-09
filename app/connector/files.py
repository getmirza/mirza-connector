"""Short-lived in-memory store for generated audio (TTS download links)."""

import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass


@dataclass
class StoredFile:
    """A stored blob and its expiry."""

    data: bytes
    content_type: str
    expires_at: float


class FileTooLargeError(ValueError):
    """Raised when a single file exceeds the per-file limit."""


class TtlFileStore:
    """Unguessable-token blob store with TTL and a total size cap."""

    def __init__(self, *, ttl: int, max_file: int, max_total: int) -> None:
        """Configure TTL (seconds), per-file and total byte limits."""
        self._ttl = ttl
        self._max_file = max_file
        self._max_total = max_total
        self._items: OrderedDict[str, StoredFile] = OrderedDict()
        self._total = 0

    def _drop(self, token: str) -> None:
        item = self._items.pop(token, None)
        if item:
            self._total -= len(item.data)

    def _evict(self, now: float) -> None:
        for token in [t for t, i in self._items.items() if i.expires_at <= now]:
            self._drop(token)

    def put(self, data: bytes, content_type: str, *, now: float | None = None) -> str:
        """Store a blob and return its random token."""
        now = time.time() if now is None else now
        if len(data) > self._max_file:
            raise FileTooLargeError
        self._evict(now)
        while self._items and self._total + len(data) > self._max_total:
            self._drop(next(iter(self._items)))
        token = secrets.token_urlsafe(24)
        self._items[token] = StoredFile(data, content_type, now + self._ttl)
        self._total += len(data)
        return token

    def get(self, token: str, *, now: float | None = None) -> StoredFile | None:
        """Return the blob unless unknown or expired."""
        now = time.time() if now is None else now
        item = self._items.get(token)
        if item is None:
            return None
        if item.expires_at <= now:
            self._drop(token)
            return None
        return item

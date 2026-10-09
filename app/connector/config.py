"""Environment-driven settings."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """Connector settings, read from the environment."""

    public_base_url: str
    mcp_path: str
    usso_base_url: str
    ai_toolkit_base_url: str
    file_ttl_seconds: int
    file_max_bytes: int
    file_store_max_bytes: int
    task_wait_seconds: int

    @classmethod
    def from_env(cls) -> "Settings":
        """Build settings from environment variables."""
        env = os.environ.get
        return cls(
            public_base_url=env("PUBLIC_BASE_URL", "https://getmirza.ir").rstrip("/"),
            mcp_path=env("MCP_PATH", "/mcp"),
            usso_base_url=env("USSO_BASE_URL", "https://sso.getmirza.ir").rstrip("/"),
            ai_toolkit_base_url=env(
                "AI_TOOLKIT_BASE_URL", "http://ai-toolkit:8000/api/ai/v1"
            ).rstrip("/"),
            file_ttl_seconds=int(env("FILE_TTL_SECONDS", "3600")),
            file_max_bytes=int(env("FILE_MAX_BYTES", str(25 * 1024 * 1024))),
            file_store_max_bytes=int(
                env("FILE_STORE_MAX_BYTES", str(256 * 1024 * 1024))
            ),
            task_wait_seconds=int(env("TASK_WAIT_SECONDS", "90")),
        )

    @property
    def mcp_url(self) -> str:
        """Public URL of the MCP endpoint."""
        return f"{self.public_base_url}{self.mcp_path}"

    @property
    def files_prefix(self) -> str:
        """Public path prefix for temporary downloads."""
        return f"{self.mcp_path}-files"

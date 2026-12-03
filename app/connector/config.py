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
    korsi_store_key: str = ""
    korsi_db_path: str = "/data/korsi.db"
    korsi_trusted_api_bases: tuple[str, ...] = ("https://*.korsi.ai/plugin/v1",)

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
            korsi_store_key=env("KORSI_STORE_KEY", ""),
            korsi_db_path=env("KORSI_DB_PATH", "/data/korsi.db"),
            korsi_trusted_api_bases=tuple(
                b.strip()
                for b in env(
                    "KORSI_TRUSTED_API_BASES", "https://*.korsi.ai/plugin/v1"
                ).split(",")
                if b.strip()
            ),
        )

    @property
    def mcp_url(self) -> str:
        """Public URL of the MCP endpoint."""
        return f"{self.public_base_url}{self.mcp_path}"

    @property
    def files_prefix(self) -> str:
        """Public path prefix for temporary downloads."""
        return f"{self.mcp_path}-files"

    @property
    def korsi_prefix(self) -> str:
        """Path of the Korsi plugin's ``base_url`` on the public host."""
        return "/korsi-plugin"

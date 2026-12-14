"""Application configuration via pydantic-settings.

All environment variables are read here and nowhere else.
Secrets use ``SecretStr`` so they never appear in logs or repr.
"""

from __future__ import annotations

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration loaded from environment / .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Core ---
    app_env: str = "local"
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://supportmesh:supportmesh@localhost:5433/supportmesh"
    )

    # --- LLM ---
    llm_provider: str = "fake"
    llm_model: str = "fake"
    triage_model: str = ""  # falls back to llm_model
    fallback_llm_provider: str = ""  # e.g. "ollama"
    fallback_llm_model: str = ""  # e.g. "gemma4:12b"
    ollama_base_url: str = "http://localhost:11434"
    llm_api_key: SecretStr = SecretStr("")
    fallback_llm_api_key: SecretStr = SecretStr("")

    # --- Embeddings ---
    embedding_provider: str = "fake"
    embedding_model: str = "fake"

    # --- Auth ---
    api_keys: str = ""  # comma-separated
    customer_access_keys: dict[str, SecretStr] = {}
    staff_access_keys: dict[str, SecretStr] = {}
    lead_access_keys: dict[str, SecretStr] = {}
    approver_token: SecretStr = SecretStr("")

    # --- Observability ---
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr = SecretStr("")
    langsmith_project: str = "supportmesh-dev"

    # --- Limits ---
    auto_refund_limit_paise: int = 200_000  # ₹2,000
    max_message_chars: int = 2_000
    max_tool_calls_per_run: int = 6
    graph_recursion_limit: int = 25
    graph_node_timeout_seconds: float = 60.0
    rate_limit_per_min: int = 20
    agent_test_rate_per_min: int = Field(default=5, ge=1, le=30)
    visitor_daily_limit: int = Field(default=10, ge=1)
    visitor_global_daily_limit: int = Field(default=50, ge=1)
    daily_ticket_cap: int = 200

    # --- Derived helpers (not env vars) ---

    @property
    def api_key_set(self) -> set[str]:
        """Return the set of valid API keys."""
        return {k.strip() for k in self.api_keys.split(",") if k.strip()}

    @property
    def effective_triage_model(self) -> str:
        """Return the triage model, falling back to the main model."""
        return self.triage_model or self.llm_model


def get_settings() -> Settings:
    """Construct and return a ``Settings`` instance.

    Call once at startup and inject via FastAPI dependency or module-level
    reference — not on every request.
    """
    return Settings()

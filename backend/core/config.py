"""Application configuration loaded via Pydantic Settings from root .env."""

from functools import lru_cache
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = REPO_ROOT / ".env"


class Settings(BaseSettings):
    """Typed environment settings for the RAG chatbot backend."""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE) if ENV_FILE.exists() else ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Google Gemini API
    google_api_key: str = Field(default="", alias="GOOGLE_API_KEY")
    gemini_chat_model: str = Field(default="gemini-2.5-flash", alias="GEMINI_CHAT_MODEL")
    gemini_embedding_model: str = Field(
        default="models/gemini-embedding-001", alias="GEMINI_EMBEDDING_MODEL"
    )
    embedding_dimension: int = Field(default=768, alias="EMBEDDING_DIMENSION")
    embedding_tpm_budget: int = Field(default=25000, alias="EMBEDDING_TPM_BUDGET")

    # API Server & Auth
    api_host: str = Field(default="0.0.0.0", alias="API_HOST")
    api_port: int = Field(default=8000, alias="API_PORT")
    api_reload: bool = Field(default=True, alias="API_RELOAD")
    api_key: str = Field(default="", alias="API_KEY")
    allowed_origins: str = Field(
        default="http://localhost:3000,http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://localhost:8080",
        alias="ALLOWED_ORIGINS",
    )

    # Part 7: Owner-Only Admin Dashboard JWT Auth
    admin_username: str = Field(default="admin", alias="ADMIN_USERNAME")
    admin_password: str = Field(default="", alias="ADMIN_PASSWORD")
    jwt_secret_key: str = Field(default="", alias="JWT_SECRET_KEY")
    jwt_expire_minutes: int = Field(default=1440, ge=5, alias="JWT_EXPIRE_MINUTES")

    # Rate Limiting & SSRF Security
    rate_limit_enabled: bool = Field(default=True, alias="RATE_LIMIT_ENABLED")
    rate_limit_public_chat_ip: str = Field(default="20/minute", alias="RATE_LIMIT_PUBLIC_CHAT_IP")
    rate_limit_public_chat_tenant: str = Field(
        default="60/minute", alias="RATE_LIMIT_PUBLIC_CHAT_TENANT"
    )
    rate_limit_ingest: str = Field(default="5/minute", alias="RATE_LIMIT_INGEST")
    rate_limit_chat: str = Field(default="60/minute", alias="RATE_LIMIT_CHAT")
    rate_limit_widget_config: str = Field(default="120/minute", alias="RATE_LIMIT_WIDGET_CONFIG")
    allow_private_ingest_urls: bool = Field(default=False, alias="ALLOW_PRIVATE_INGEST_URLS")

    # Part 4: Async Ingestion, Session Memory, Encryption & SPA Fallback
    ingest_batch_size: int = Field(default=15, alias="INGEST_BATCH_SIZE")
    max_ingest_urls: int = Field(default=250, alias="MAX_INGEST_URLS")
    session_ttl_hours: int = Field(default=24, alias="SESSION_TTL_HOURS")
    session_cleanup_interval_seconds: int = Field(
        default=3600, alias="SESSION_CLEANUP_INTERVAL_SECONDS"
    )
    chat_history_window: int = Field(default=6, alias="CHAT_HISTORY_WINDOW")
    chat_encryption_key: str = Field(default="", alias="CHAT_ENCRYPTION_KEY")
    enable_playwright_fallback: bool = Field(default=False, alias="ENABLE_PLAYWRIGHT_FALLBACK")

    # Part 6: Bounded Agentic RAG & Feedback
    agentic_rag_enabled: bool = Field(default=True, alias="AGENTIC_RAG_ENABLED")
    agent_max_steps: int = Field(default=3, ge=1, le=3, alias="AGENT_MAX_STEPS")
    rate_limit_feedback: str = Field(default="30/minute", alias="RATE_LIMIT_FEEDBACK")

    # PostgreSQL + pgvector Database
    database_url: str = Field(
        default="postgresql+asyncpg://chatbot:chatbot@localhost:5432/chatbot_rag",
        alias="DATABASE_URL",
    )
    db_pool_size: int = Field(default=5, alias="DB_POOL_SIZE")
    db_max_overflow: int = Field(default=10, alias="DB_MAX_OVERFLOW")
    db_echo: bool = Field(default=False, alias="DB_ECHO")

    @property
    def allowed_origins_list(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    def validate_required(self) -> None:
        if not self.google_api_key or self.google_api_key == "your_google_api_key":
            raise ValueError("GOOGLE_API_KEY is missing or still set to the placeholder value.")
        if not self.api_key or self.api_key == "your_secure_api_key_here":
            raise ValueError("API_KEY is missing or still set to the placeholder value.")
        if not self.database_url:
            raise ValueError("DATABASE_URL is missing.")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()

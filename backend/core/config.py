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
        default="http://localhost:3000,http://localhost:8000,http://localhost:8080",
        alias="ALLOWED_ORIGINS",
    )

    # Vector DB Storage
    vector_db_path: str = Field(default="backend/data/vector_db", alias="VECTOR_DB_PATH")

    @property
    def resolved_vector_db_path(self) -> Path:
        path = Path(self.vector_db_path)
        if not path.is_absolute():
            path = REPO_ROOT / path
        return path

    @property
    def allowed_origins_list(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    def validate_required(self) -> None:
        if not self.google_api_key or self.google_api_key == "your_google_api_key":
            raise ValueError("GOOGLE_API_KEY is missing or still set to the placeholder value.")
        if not self.api_key or self.api_key == "your_secure_api_key_here":
            raise ValueError("API_KEY is missing or still set to the placeholder value.")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()

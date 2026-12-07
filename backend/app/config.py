"""Application settings, read from environment variables or backend/.env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    environment: Literal["development", "production", "test"] = "development"

    # Database. Local development uses SQLite; production uses Supabase PostgreSQL,
    # e.g. postgresql+psycopg://user:password@host:5432/postgres
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'offernote.db').as_posix()}"

    # Object storage. "local" stores files under data/storage; "supabase" uses Supabase Storage,
    # through its S3 protocol when S3 access keys are set, otherwise its REST API with the service-role key.
    storage_backend: Literal["local", "supabase"] = "local"
    local_storage_dir: Path = BACKEND_DIR / "data" / "storage"
    supabase_bucket: str = "offernote"
    supabase_s3_endpoint: str = ""
    supabase_s3_region: str = ""
    supabase_s3_access_key_id: str = ""
    supabase_s3_secret_access_key: str = ""
    supabase_url: str = ""
    supabase_service_role_key: str = ""

    # Sessions and cookies
    session_cookie_name: str = "offernote_session"
    csrf_cookie_name: str = "offernote_csrf"
    session_hours: int = Field(default=8, ge=1, le=24)
    cookie_secure: bool = False  # must be True in production (HTTPS)
    cors_origins: list[str] = ["http://localhost:5173"]

    # Login protection
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    login_rate_limit_per_minute: int = 10
    min_password_length: int = 12

    # Uploads and processing
    max_upload_mb: int = 50
    pages_per_batch: int = Field(default=25, ge=1, le=100)
    digital_text_min_chars: int = 40  # pages with less embedded text are treated as scanned

    # OCR for scanned pages: openparser (prototype) or google (Vision REST with an API key).
    ocr_provider: Literal["openparser", "google"] = "openparser"
    openparser_api_key: str = ""
    openparser_ocr_model: str = "paddleocr-vl-1.8"
    google_vision_api_key: str = ""
    ocr_dpi: int = 200
    # Highest confidentiality level that may be sent to external OCR / LLM providers.
    # Raise to "confidential" only with the bank's written approval.
    external_processing_max_level: Literal["public", "internal", "confidential"] = "internal"

    # OpenRouter LLM
    openrouter_api_key: str = ""
    openrouter_model: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    @field_validator("database_url")
    @classmethod
    def _use_psycopg3(cls, v: str) -> str:
        # Neon / Supabase give "postgresql://" or "postgres://"; SQLAlchemy needs the psycopg (v3) driver name.
        v = v.strip()
        for prefix in ("postgresql://", "postgres://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def ocr_enabled(self) -> bool:
        return bool(self.openparser_api_key if self.ocr_provider == "openparser" else self.google_vision_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()

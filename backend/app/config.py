"""Application settings, read from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    # PostgreSQL (Neon)
    database_url: str

    # Supabase Storage, accessed through its S3 protocol. The bucket is private.
    supabase_s3_endpoint: str
    supabase_s3_region: str
    supabase_s3_access_key_id: str
    supabase_s3_secret_access_key: str
    supabase_bucket: str = "offernote"

    # Sessions and cookies (served over HTTPS only)
    session_cookie_name: str = "offernote_session"
    csrf_cookie_name: str = "offernote_csrf"
    session_hours: int = Field(default=8, ge=1, le=24)

    # Login protection
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    login_rate_limit_per_minute: int = 10
    min_password_length: int = 12

    # Uploads and processing
    max_upload_mb: int = 50
    pages_per_batch: int = Field(default=25, ge=1, le=100)
    digital_text_min_chars: int = 40  # pages with less embedded text are treated as scanned

    # OCR for scanned pages
    ocr_provider: Literal["openparser", "google"] = "openparser"
    openparser_api_key: str = ""
    openparser_ocr_model: str = "paddleocr-vl-1.8"
    google_vision_api_key: str = ""
    ocr_dpi: int = 200
    # Highest confidentiality level that may be sent to external OCR or AI providers.
    external_processing_max_level: Literal["public", "internal", "confidential"] = "internal"

    # Language model through OpenRouter
    openrouter_api_key: str = ""
    openrouter_model: str = "anthropic/claude-haiku-5.5"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    @field_validator("database_url")
    @classmethod
    def _use_psycopg3(cls, v: str) -> str:
        # Neon gives "postgresql://" or "postgres://"; SQLAlchemy needs the psycopg (v3) driver name.
        v = v.strip()
        for prefix in ("postgresql://", "postgres://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def ocr_enabled(self) -> bool:
        return bool(self.openparser_api_key if self.ocr_provider == "openparser" else self.google_vision_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()

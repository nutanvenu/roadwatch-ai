import re
from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDER = re.compile(
    r"(change[-_ ]?me|replace|placeholder|development|example|dummy|insecure|local[-_ ]?only)",
    re.IGNORECASE,
)


class Settings(BaseSettings):
    """Runtime configuration. Every value can be set through an environment variable."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+asyncpg://roadwatch:roadwatch@localhost:5433/roadwatch"

    auth_secret: str = Field(
        default="local-only-insecure-auth-secret-change-me-0000", min_length=32
    )
    contact_encryption_key: str | None = None
    access_token_minutes: int = 15
    refresh_token_hours: int = 12
    cookie_secure: bool = False
    login_max_failures: int = 5
    login_lockout_minutes: int = 15

    object_storage_endpoint: str = "http://localhost:9100"
    object_storage_public_endpoint: str | None = None
    object_storage_bucket: str = "roadwatch-evidence"
    object_storage_access_key: str = "roadwatch"
    object_storage_secret_key: str = "roadwatch-minio-dev"
    object_storage_region: str = "us-east-1"
    signed_url_seconds: int = Field(default=120, ge=10, le=900)

    ai_provider: Literal["mock"] = "mock"
    ai_api_key: str | None = None
    ocr_provider: Literal["mock"] = "mock"
    model_name: str = "roadwatch-mock-classifier"

    map_tile_url: str = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    map_attribution: str = "&copy; OpenStreetMap contributors"
    app_base_url: str = "http://localhost:5173"
    api_base_url: str = "http://localhost:8100"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    tenant_id_default: str = "demo-municipality"
    timezone_default: str = "America/Toronto"

    feature_real_notifications: bool = False
    demo_mode: bool = True

    max_upload_bytes: int = 10 * 1024 * 1024
    max_evidence_per_report: int = 5
    max_image_pixels: int = 40_000_000
    upload_token_minutes: int = 30

    public_report_limit_per_hour: int = 30
    public_upload_limit_per_hour: int = 60
    public_receipt_limit_per_hour: int = 120
    login_limit_per_15_minutes: int = 20
    rate_limit_enabled: bool = True

    @model_validator(mode="after")
    def validate_settings(self) -> "Settings":
        if self.feature_real_notifications:
            raise ValueError(
                "FEATURE_REAL_NOTIFICATIONS must be false: this prototype has no real "
                "notification provider and never sends external messages"
            )
        if self.environment == "production":
            if _PLACEHOLDER.search(self.auth_secret):
                raise ValueError("production AUTH_SECRET must be a non-placeholder secret")
            if not self.contact_encryption_key:
                raise ValueError("production CONTACT_ENCRYPTION_KEY must be configured")
            if not self.cookie_secure:
                raise ValueError("production requires COOKIE_SECURE=true")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def signing_endpoint(self) -> str:
        return self.object_storage_public_endpoint or self.object_storage_endpoint


@lru_cache
def get_settings() -> Settings:
    return Settings()

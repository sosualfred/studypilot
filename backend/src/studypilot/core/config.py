"""Settings, loaded once from the environment (prefix SP_ unless noted, see ARCHITECTURE.md 11)."""

from decimal import Decimal
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

CsvList = Annotated[list[str], NoDecode]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SP_", env_ignore_empty=True, extra="ignore", frozen=True
    )

    env: Literal["dev", "test", "prod"] = "dev"
    base_url: str = "http://localhost:5173"
    database_url: str
    dbos_system_database_url: str
    enc_keys: dict[str, SecretStr] = {}
    enc_active_kid: str = ""
    allowed_google_emails: CsvList = []
    multi_user: bool = False
    default_timezone: str = "America/Toronto"
    monthly_budget_usd: Decimal | None = None  # overrides budgets.monthly_total_usd
    log_level: str = "INFO"
    fastembed_cache: str = "/models/fastembed"
    s3_endpoint_url: str | None = None
    s3_bucket: str = "studypilot-dev"
    s3_access_key_id: SecretStr | None = None
    s3_secret_access_key: SecretStr | None = None
    s3_region: str = "auto"

    google_oauth_client_id: str = Field("", validation_alias="GOOGLE_OAUTH_CLIENT_ID")
    google_oauth_client_secret: SecretStr = Field(
        SecretStr(""), validation_alias="GOOGLE_OAUTH_CLIENT_SECRET"
    )
    anthropic_api_key: SecretStr = Field(SecretStr(""), validation_alias="ANTHROPIC_API_KEY")
    gemini_api_key: SecretStr = Field(SecretStr(""), validation_alias="GEMINI_API_KEY")
    openai_api_key: SecretStr = Field(SecretStr(""), validation_alias="OPENAI_API_KEY")
    youtube_api_key: SecretStr = Field(SecretStr(""), validation_alias="YOUTUBE_API_KEY")
    brave_search_api_key: SecretStr = Field(SecretStr(""), validation_alias="BRAVE_SEARCH_API_KEY")
    # OTEL_EXPORTER_OTLP_HEADERS is read by the OpenTelemetry SDK itself.
    otel_exporter_otlp_endpoint: str | None = Field(
        None, validation_alias="OTEL_EXPORTER_OTLP_ENDPOINT"
    )

    @field_validator("allowed_google_emails", mode="before")
    @classmethod
    def _split_csv(cls, v: object) -> object:
        return [s.strip() for s in v.split(",") if s.strip()] if isinstance(v, str) else v


@lru_cache
def get_settings() -> Settings:
    return Settings()  # pyright: ignore[reportCallIssue]  # required fields come from the env

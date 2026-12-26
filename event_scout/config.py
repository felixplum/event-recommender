import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator


class SourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    url: HttpUrl
    enabled: bool = True


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sources: list[SourceConfig] = Field(min_length=1)
    interest_rules: str = Field(min_length=1)
    telegram_chat_id: str = Field(min_length=1, max_length=100)
    model: str = "mistral-large-latest"
    timezone: str = "Europe/Berlin"
    database_path: Path = Path("/var/lib/event-scout/event-scout.db")
    request_timeout_seconds: float = Field(default=30, gt=0, le=300)
    max_http_attempts: int = Field(default=3, ge=1, le=10)
    max_html_chars: int = Field(default=100_000, ge=1_000, le=1_000_000)
    max_events_per_source: int = Field(default=200, ge=1, le=2_000)
    assessment_batch_size: int = Field(default=20, ge=1, le=100)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError:
            raise ValueError(f"Unknown timezone: {value}") from None
        return value

    @field_validator("telegram_chat_id", mode="before")
    @classmethod
    def stringify_chat_id(cls, value: object) -> str:
        if value is None:
            raise ValueError("telegram_chat_id is required")
        return str(value).strip()

    @model_validator(mode="after")
    def validate_unique_sources(self) -> "Config":
        urls = [str(source.url) for source in self.sources]
        if len(urls) != len(set(urls)):
            raise ValueError("Source URLs must be unique")
        return self


@dataclass(frozen=True)
class Secrets:
    mistral_api_key: str
    telegram_bot_token: str


def load_config(path: Path) -> Config:
    with path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    return Config.model_validate(data)


def load_secrets(environ: Mapping[str, str] | None = None) -> Secrets:
    values = os.environ if environ is None else environ
    mistral_api_key = values.get("MISTRAL_API_KEY", "").strip()
    telegram_bot_token = values.get("TELEGRAM_BOT_TOKEN", "").strip()
    missing = []
    if not mistral_api_key:
        missing.append("MISTRAL_API_KEY")
    if not telegram_bot_token:
        missing.append("TELEGRAM_BOT_TOKEN")
    if missing:
        raise ValueError(f"Missing required environment variables: {', '.join(missing)}")
    return Secrets(
        mistral_api_key=mistral_api_key,
        telegram_bot_token=telegram_bot_token,
    )

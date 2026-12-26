from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256

from pydantic import BaseModel, ConfigDict, Field


class ParseRules(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_selector: str = Field(min_length=1, max_length=500)
    title_selector: str | None = Field(default=None, max_length=500)
    start_selector: str | None = Field(default=None, max_length=500)
    url_selector: str | None = Field(default=None, max_length=500)
    url_attribute: str = Field(default="href", min_length=1, max_length=100)
    description_selector: str | None = Field(default=None, max_length=500)
    category_selector: str | None = Field(default=None, max_length=500)
    dayfirst: bool = True


class RawEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    starts_at: str = Field(min_length=1, max_length=100)
    url: str | None = Field(default=None, max_length=1_000)
    description: str = Field(default="", max_length=2_000)
    category: str | None = Field(default=None, max_length=200)
    evidence: str = Field(min_length=1, max_length=1_000)


class Assessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0)
    match: bool
    reason: str = Field(min_length=1, max_length=500)


@dataclass(frozen=True)
class Event:
    source_key: str
    source_name: str
    source_url: str
    title: str
    starts_at: datetime
    url: str
    description: str = ""
    category: str | None = None

    @property
    def fingerprint(self) -> str:
        value = "\0".join(
            [
                self.source_key,
                self.url,
                self.title,
                self.starts_at.astimezone(UTC).isoformat(),
            ]
        )
        return sha256(value.encode()).hexdigest()


@dataclass(frozen=True)
class StoredEvent:
    event: Event
    assessment_match: bool | None = None
    assessment_reason: str | None = None


@dataclass(frozen=True)
class Page:
    url: str
    html: str


@dataclass(frozen=True)
class Notification:
    id: int
    dedupe_key: str
    kind: str
    payload: str
    event_fingerprints: tuple[str, ...]
    status: str


@dataclass(frozen=True)
class SourceStoreResult:
    baseline: bool
    new_events: int


@dataclass
class RunResult:
    baseline_sources: int = 0
    new_events: int = 0
    assessed_events: int = 0
    matched_events: int = 0
    notifications_sent: int = 0
    notifications_pending: int = 0
    failures: list[str] = field(default_factory=list)
    dry_run_messages: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "baseline_sources": self.baseline_sources,
            "new_events": self.new_events,
            "assessed_events": self.assessed_events,
            "matched_events": self.matched_events,
            "notifications_sent": self.notifications_sent,
            "notifications_pending": self.notifications_pending,
            "failures": self.failures,
            "dry_run_messages": self.dry_run_messages,
        }

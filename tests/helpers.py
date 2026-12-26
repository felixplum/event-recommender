from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from event_scout.config import SourceConfig
from event_scout.mistral import MistralError
from event_scout.models import Assessment, Event, Page, ParseRules, RawEvent
from event_scout.telegram import TelegramError


def read_fixture(name: str) -> str:
    return (Path(__file__).parent / "fixtures" / name).read_text(encoding="utf-8")


def make_source(url: str = "https://merlinstuttgart.de/", name: str = "Merlin") -> SourceConfig:
    return SourceConfig(name=name, url=url)


def make_rules() -> ParseRules:
    return ParseRules(
        item_selector="article.event",
        title_selector=".title",
        start_selector=".date",
        url_selector=".details",
        description_selector=".description",
        category_selector=".category",
    )


def make_event(
    title: str = "POP FREAKS",
    starts_at: datetime | None = None,
    url: str = "https://merlinstuttgart.de/events/pop-freaks",
    source: SourceConfig | None = None,
    category: str | None = "Konzert",
) -> Event:
    source = source or make_source()
    return Event(
        source_key=str(source.url),
        source_name=source.name,
        source_url=str(source.url),
        title=title,
        starts_at=starts_at
        or datetime(2027, 1, 13, 19, 0, tzinfo=ZoneInfo("Europe/Berlin")),
        url=url,
        description=f"{title} description",
        category=category,
    )


def make_raw(
    title: str = "POP FREAKS",
    starts_at: str = "2027-01-13T19:00:00+01:00",
    url: str | None = "/events/pop-freaks",
    evidence: str | None = None,
) -> RawEvent:
    return RawEvent(
        title=title,
        starts_at=starts_at,
        url=url,
        description=f"{title} description",
        category="Konzert",
        evidence=evidence or title,
    )


class FakeFetcher:
    def __init__(self, pages: dict[str, Page | Exception]) -> None:
        self.pages = pages
        self.calls: list[str] = []

    def fetch(self, url: str) -> Page:
        self.calls.append(url)
        value = self.pages[url]
        if isinstance(value, Exception):
            raise value
        return value


class FakeMistral:
    def __init__(
        self,
        rules: ParseRules | Exception | None = None,
        raw_events: list[RawEvent] | Exception | None = None,
        matcher: object = None,
    ) -> None:
        self.rules = rules
        self.raw_events = raw_events or []
        self.matcher = matcher or (lambda event: "jazz" in event.title.lower())
        self.generate_calls: list[dict[str, object]] = []
        self.extract_calls: list[dict[str, object]] = []
        self.assess_calls: list[list[str]] = []
        self.assessment_error: Exception | None = None

    def generate_parse_rules(self, **kwargs: object) -> ParseRules:
        self.generate_calls.append(kwargs)
        if isinstance(self.rules, Exception):
            raise self.rules
        if self.rules is None:
            raise MistralError("No parsing rules available")
        return self.rules

    def extract_events(self, **kwargs: object) -> list[RawEvent]:
        self.extract_calls.append(kwargs)
        if isinstance(self.raw_events, Exception):
            raise self.raw_events
        return self.raw_events

    def assess_events(self, events: list[Event], interest_rules: str) -> list[Assessment]:
        self.assess_calls.append([event.title for event in events])
        if self.assessment_error:
            raise self.assessment_error
        return [
            Assessment(
                index=index,
                match=bool(self.matcher(event)),
                reason="Matched the configured interests" if self.matcher(event) else "No match",
            )
            for index, event in enumerate(events)
        ]


class FakeTelegram:
    def __init__(self, failures_remaining: int = 0) -> None:
        self.failures_remaining = failures_remaining
        self.attempts: list[tuple[str, str]] = []
        self.sent: list[tuple[str, str]] = []

    def send_message(self, chat_id: str, text: str) -> None:
        self.attempts.append((chat_id, text))
        if self.failures_remaining:
            self.failures_remaining -= 1
            raise TelegramError("Temporary failure")
        self.sent.append((chat_id, text))

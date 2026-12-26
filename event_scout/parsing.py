import re
from datetime import datetime
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from bs4.element import Tag
from dateutil import parser as date_parser

from event_scout.config import SourceConfig
from event_scout.models import Event, Page, ParseRules, RawEvent


class ParseError(Exception):
    pass


def normalize_text(value: str) -> str:
    return " ".join(value.split())


class EventParser:
    def __init__(self, timezone: str, max_events: int) -> None:
        self._timezone = ZoneInfo(timezone)
        self._max_events = max_events

    def parse(self, page: Page, source: SourceConfig, rules: ParseRules) -> list[Event]:
        soup = BeautifulSoup(page.html, "html.parser")
        try:
            items = soup.select(rules.item_selector)
        except Exception:
            raise ParseError("Invalid item selector") from None
        if not items:
            raise ParseError("Item selector matched no elements")
        self._check_limit(len(items))
        events = [
            self._parse_item(page, source, rules, item, index)
            for index, item in enumerate(items, start=1)
        ]
        return self._deduplicate(events)

    def from_raw(
        self,
        page: Page,
        source: SourceConfig,
        raw_events: list[RawEvent],
    ) -> list[Event]:
        if not raw_events:
            raise ParseError("Direct extraction returned no events")
        self._check_limit(len(raw_events))
        visible_text = normalize_text(
            BeautifulSoup(page.html, "html.parser").get_text(" ", strip=True)
        )
        events = []
        for index, raw in enumerate(raw_events, start=1):
            if normalize_text(raw.evidence) not in visible_text:
                raise ParseError(f"Direct extraction item {index} has unsupported evidence")
            if not re.search(r"\d{1,2}:\d{2}", raw.starts_at):
                raise ParseError(f"Direct extraction item {index} has no start time")
            starts_at = self._parse_datetime(raw.starts_at, dayfirst=True, item_index=index)
            url = urljoin(page.url, raw.url) if raw.url else str(source.url)
            events.append(
                Event(
                    source_key=str(source.url),
                    source_name=source.name,
                    source_url=str(source.url),
                    title=normalize_text(raw.title),
                    starts_at=starts_at,
                    url=url,
                    description=normalize_text(raw.description),
                    category=normalize_text(raw.category) if raw.category else None,
                )
            )
        return self._deduplicate(events)

    def _parse_item(
        self,
        page: Page,
        source: SourceConfig,
        rules: ParseRules,
        item: Tag,
        index: int,
    ) -> Event:
        title = self._text(item, rules.title_selector)
        start_text = self._text(item, rules.start_selector)
        if not title or not start_text:
            raise ParseError(f"Item {index} is missing a title or start")
        starts_at = self._parse_datetime(start_text, rules.dayfirst, index)
        link = self._link(item, rules)
        href = link.get(rules.url_attribute) if link else None
        url = urljoin(page.url, str(href)) if href else str(source.url)
        return Event(
            source_key=str(source.url),
            source_name=source.name,
            source_url=str(source.url),
            title=title,
            starts_at=starts_at,
            url=url,
            description=self._text(item, rules.description_selector),
            category=self._text(item, rules.category_selector) or None,
        )

    def _link(self, item: Tag, rules: ParseRules) -> Tag | None:
        if rules.url_selector is not None:
            return self._select(item, rules.url_selector)
        if item.has_attr(rules.url_attribute):
            return item
        try:
            return item.select_one(f"a[{rules.url_attribute}]")
        except Exception:
            raise ParseError("Invalid URL attribute") from None

    def _text(self, item: Tag, selector: str | None) -> str:
        element = self._select(item, selector)
        return normalize_text(element.get_text(" ", strip=True)) if element else ""

    def _select(self, item: Tag, selector: str | None) -> Tag | None:
        if selector is None:
            return item
        try:
            return item.select_one(selector)
        except Exception:
            raise ParseError(f"Invalid selector: {selector}") from None

    def _parse_datetime(self, value: str, dayfirst: bool, item_index: int) -> datetime:
        cleaned = normalize_text(value).replace(",", " ")
        cleaned = re.sub(
            r"^(?:Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonnabend|Sonntag|"
            r"Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\s*",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = normalize_text(re.sub(r"\bUhr\b", "", cleaned, flags=re.IGNORECASE))
        cleaned = re.sub(r"(\d{4})(?=\d{1,2}:\d{2})", r"\1 ", cleaned)
        if not re.search(r"\d{1,2}:\d{2}", cleaned) or not re.search(r"\b\d{4}\b", cleaned):
            raise ParseError(f"Item {item_index} has an invalid start: {value[:100]}")
        has_numeric_date = re.search(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}", cleaned)
        has_named_date = re.search(r"[A-Za-z]{3,}\s+\d{1,2}", cleaned)
        if not has_numeric_date and not has_named_date:
            raise ParseError(f"Item {item_index} has an invalid start: {value[:100]}")
        try:
            parsed = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        except ValueError:
            try:
                parsed = date_parser.parse(cleaned, dayfirst=dayfirst, fuzzy=True)
            except (ValueError, OverflowError):
                raise ParseError(f"Item {item_index} has an invalid start: {value[:100]}") from None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=self._timezone)
        return parsed

    def _check_limit(self, count: int) -> None:
        if count > self._max_events:
            raise ParseError(f"Event count {count} exceeds the configured limit {self._max_events}")

    def _deduplicate(self, events: list[Event]) -> list[Event]:
        return list({event.fingerprint: event for event in events}.values())

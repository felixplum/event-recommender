import pytest

from event_scout.config import SourceConfig
from event_scout.models import Page, ParseRules
from event_scout.parsing import EventParser, ParseError
from tests.helpers import make_raw, read_fixture


def parser() -> EventParser:
    return EventParser("Europe/Berlin", max_events=200)


def page(source: SourceConfig, fixture: str = "listing.html") -> Page:
    return Page(url=str(source.url), html=read_fixture(fixture))


def test_parse_listing(source: SourceConfig, rules: ParseRules) -> None:
    events = parser().parse(page(source), source, rules)
    assert [event.title for event in events] == ["POP FREAKS", "Improtheater Stuttgart"]
    assert events[0].starts_at.isoformat() == "2027-01-13T19:00:00+01:00"
    assert events[0].url == "https://merlinstuttgart.de/events/pop-freaks"
    assert events[0].category == "Konzert"


def test_duplicate_items_are_deduplicated(source: SourceConfig, rules: ParseRules) -> None:
    duplicate_page = Page(url=str(source.url), html=read_fixture("listing.html") * 2)
    events = parser().parse(duplicate_page, source, rules)
    assert len(events) == 2


def test_changed_layout_raises(source: SourceConfig, rules: ParseRules) -> None:
    with pytest.raises(ParseError, match="matched no elements"):
        parser().parse(page(source, "changed.html"), source, rules)


def test_missing_start_raises(source: SourceConfig, rules: ParseRules) -> None:
    broken = Page(
        url=str(source.url),
        html=read_fixture("listing.html").replace(
            "Mittwoch13.01.202719:00 Uhr", "", 1
        ),
    )
    with pytest.raises(ParseError, match="missing a title or start"):
        parser().parse(broken, source, rules)


def test_invalid_date_raises(source: SourceConfig, rules: ParseRules) -> None:
    broken = Page(
        url=str(source.url),
        html=read_fixture("listing.html").replace("13.01.2027", "not-a-date", 1),
    )
    with pytest.raises(ParseError, match="invalid start"):
        parser().parse(broken, source, rules)


def test_direct_extraction_validates_evidence(source: SourceConfig) -> None:
    events = parser().from_raw(page(source), source, [make_raw()])
    assert events[0].title == "POP FREAKS"
    assert events[0].url == "https://merlinstuttgart.de/events/pop-freaks"


def test_direct_extraction_rejects_unsupported_evidence(source: SourceConfig) -> None:
    with pytest.raises(ParseError, match="unsupported evidence"):
        parser().from_raw(page(source), source, [make_raw(evidence="Invented text")])


def test_direct_extraction_requires_a_time(source: SourceConfig) -> None:
    with pytest.raises(ParseError, match="no start time"):
        parser().from_raw(page(source), source, [make_raw(starts_at="2027-01-13")])


def test_event_limit_is_enforced(source: SourceConfig, rules: ParseRules) -> None:
    limited = EventParser("Europe/Berlin", max_events=1)
    with pytest.raises(ParseError, match="exceeds the configured limit"):
        limited.parse(page(source), source, rules)


def test_malformed_html_can_be_extracted(source: SourceConfig) -> None:
    raw = make_raw(
        title="Broken Event",
        starts_at="2027-01-20T19:30:00+01:00",
        url="/events/broken",
    )
    events = parser().from_raw(page(source, "broken.html"), source, [raw])
    assert events[0].title == "Broken Event"

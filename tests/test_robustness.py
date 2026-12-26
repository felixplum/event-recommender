from datetime import UTC, datetime, timedelta, timezone

import httpx
import pytest
from pydantic import ValidationError

from event_scout.config import Config
from event_scout.digest import build_failure_alert
from event_scout.http import FetchError, PageFetcher
from event_scout.mistral import MistralClient, MistralError
from event_scout.models import Page, ParseRules
from event_scout.parsing import EventParser, ParseError
from tests.helpers import make_event, make_rules, make_source, read_fixture


def test_fingerprint_normalizes_equivalent_timezone_offsets() -> None:
    berlin = timezone(timedelta(hours=1))
    first = make_event(starts_at=datetime(2027, 1, 13, 19, 0, tzinfo=berlin))
    second = make_event(starts_at=datetime(2027, 1, 13, 18, 0, tzinfo=UTC))
    assert first.fingerprint == second.fingerprint


@pytest.mark.parametrize("value", ["Mittwoch13.01.2027", "Mittwoch13.01.19:00"])
def test_parser_rejects_missing_time_or_year(value: str) -> None:
    source = make_source()
    rules = make_rules()
    html = read_fixture("listing.html").replace("Mittwoch13.01.202719:00 Uhr", value, 1)
    page = Page(url=str(source.url), html=html)
    with pytest.raises(ParseError, match="invalid start"):
        EventParser("Europe/Berlin", 200).parse(page, source, rules)


def test_html_limit_is_an_explicit_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("The API must not be called for oversized HTML")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    mistral = MistralClient("test-key", "model-test", 10, 1_000, 100, client=client)
    with pytest.raises(MistralError, match="exceeds the configured limit"):
        mistral.generate_parse_rules(
            "https://example.com/",
            "x" * 1_001,
            None,
            None,
        )


def test_nonretryable_fetch_error_reports_actual_attempts() -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(404)))
    fetcher = PageFetcher(10, client=client, sleeper=lambda _: None)
    with pytest.raises(FetchError, match="after 1 attempts"):
        fetcher.fetch("https://example.com/")


def test_failure_alert_preserves_line_breaks() -> None:
    alert = build_failure_alert("2027-01-04", ["First failure", "Second failure"])
    assert "\n• First failure\n• Second failure" in alert


def test_none_chat_id_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Config(
            sources=[make_source()],
            interest_rules="Jazz",
            telegram_chat_id=None,
        )


def test_parse_rules_reject_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ParseRules.model_validate({"item_selector": ".event", "script": "alert(1)"})

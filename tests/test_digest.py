from event_scout.digest import build_digest_chunks, build_failure_alert
from event_scout.models import StoredEvent
from tests.helpers import make_event


def stored(title: str, reason: str = "Matches your interest in live jazz") -> StoredEvent:
    return StoredEvent(
        event=make_event(title=title, url=f"https://example.com/{title.lower().replace(' ', '-')}"),
        assessment_match=True,
        assessment_reason=reason,
    )


def test_digest_contains_event_details() -> None:
    chunks = build_digest_chunks([stored("Jazz Night")])
    assert len(chunks) == 1
    text = chunks[0][0]
    assert "Jazz Night" in text
    assert "Why: Matches your interest in live jazz" in text
    assert "https://example.com/jazz-night" in text


def test_long_digest_is_split_within_telegram_limit() -> None:
    events = [stored(f"Event {index}", reason="Jazz " * 100) for index in range(20)]
    chunks = build_digest_chunks(events)
    assert len(chunks) > 1
    assert all(len(text) <= 4_000 for text, _ in chunks)
    assert sum(len(group) for _, group in chunks) == len(events)


def test_failure_alert_is_bounded() -> None:
    alert = build_failure_alert("2027-01-04", ["x" * 10_000])
    assert len(alert) <= 3_900
    assert alert.startswith("Event Scout failures for 2027-01-04")

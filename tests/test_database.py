from datetime import datetime
from zoneinfo import ZoneInfo

from event_scout.config import SourceConfig
from event_scout.database import Database
from event_scout.models import Assessment, ParseRules
from tests.helpers import make_event, make_rules, make_source

NOW = "2027-01-04T08:00:00+00:00"


def store_new_event(database: Database, source: SourceConfig, event) -> None:
    baseline = make_event(
        title="Baseline Event",
        url="https://merlinstuttgart.de/events/baseline",
        source=source,
    )
    database.store_events(source, [baseline], NOW)
    database.store_events(source, [baseline, event], NOW)


def test_rules_roundtrip(tmp_path, source: SourceConfig, rules: ParseRules) -> None:
    database = Database(tmp_path / "state.db")
    assert database.get_rules(str(source.url)) == (None, 0)
    database.save_rules(source, rules)
    assert database.get_rules(str(source.url)) == (rules, 1)
    database.save_rules(source, rules)
    assert database.get_rules(str(source.url)) == (rules, 2)


def test_baseline_then_new_event(tmp_path, source: SourceConfig) -> None:
    database = Database(tmp_path / "state.db")
    first = make_event(source=source)
    second = make_event(
        title="Improtheater Stuttgart",
        starts_at=datetime(2027, 2, 5, 20, 0, tzinfo=ZoneInfo("Europe/Berlin")),
        url="https://merlinstuttgart.de/events/impro",
        source=source,
        category="Bühne",
    )
    third = make_event(
        title="Jazz Night",
        starts_at=datetime(2027, 2, 12, 20, 0, tzinfo=ZoneInfo("Europe/Berlin")),
        url="https://merlinstuttgart.de/events/jazz-night",
        source=source,
    )
    assert database.store_events(source, [first, second], NOW).baseline is True
    assert database.pending_events() == []
    assert database.store_events(source, [first, second], NOW).new_events == 0
    result = database.store_events(source, [first, second, third], NOW)
    assert result.baseline is False
    assert result.new_events == 1
    assert [stored.event.title for stored in database.pending_events()] == ["Jazz Night"]


def test_non_match_is_dismissed(tmp_path, source: SourceConfig) -> None:
    database = Database(tmp_path / "state.db")
    event = make_event(source=source)
    store_new_event(database, source, event)
    assert len(database.pending_events()) == 1
    fingerprint = event.fingerprint
    database.store_assessments(
        [(fingerprint, Assessment(index=0, match=False, reason="No match"))], NOW
    )
    assert database.pending_events() == []


def test_notification_outbox_marks_events_sent(tmp_path, source: SourceConfig) -> None:
    database = Database(tmp_path / "state.db")
    event = make_event(source=source)
    store_new_event(database, source, event)
    database.store_assessments(
        [(event.fingerprint, Assessment(index=0, match=True, reason="Jazz"))], NOW
    )
    matched = database.matched_pending_events()
    database.queue_notification("digest-key", "digest", "Digest", [event.fingerprint], NOW)
    database.queue_notification("digest-key", "digest", "Digest", [event.fingerprint], NOW)
    pending = database.pending_notifications()
    assert len(pending) == 1
    database.mark_notification_sent(pending[0].id, NOW)
    assert database.pending_notifications() == []
    assert database.pending_events() == []
    assert matched[0].assessment_match is True


def test_rules_helper_is_valid() -> None:
    assert make_rules().item_selector == "article.event"
    assert make_source().name == "Merlin"

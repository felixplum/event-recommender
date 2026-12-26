from datetime import datetime

from event_scout.app import EventScout
from event_scout.config import Config
from event_scout.database import Database
from event_scout.http import FetchError
from event_scout.mistral import MistralError
from event_scout.models import Page, ParseRules
from tests.helpers import (
    FakeFetcher,
    FakeMistral,
    FakeTelegram,
    make_raw,
    make_source,
    read_fixture,
)


def build_app(
    config: Config,
    database: Database,
    pages: dict[str, Page | Exception],
    mistral: FakeMistral,
    telegram: FakeTelegram,
    clock: datetime,
    dry_run: bool = False,
) -> tuple[EventScout, FakeFetcher]:
    fetcher = FakeFetcher(pages)
    app = EventScout(
        config=config,
        database=database,
        fetcher=fetcher,
        mistral=mistral,
        telegram=telegram,
        clock=lambda: clock,
        dry_run=dry_run,
    )
    return app, fetcher


def test_first_run_baselines_and_stores_rules(config, page, rules, fixed_clock) -> None:
    database = Database(config.database_path)
    mistral = FakeMistral(rules=rules)
    telegram = FakeTelegram()
    app, _ = build_app(
        config,
        database,
        {str(config.sources[0].url): page},
        mistral,
        telegram,
        fixed_clock,
    )
    first = app.run()
    assert first.baseline_sources == 1
    assert first.new_events == 0
    assert first.notifications_sent == 0
    assert telegram.sent == []
    assert database.get_rules(str(config.sources[0].url))[1] == 1

    second = app.run()
    assert second.new_events == 0
    assert second.failures == []
    assert len(mistral.generate_calls) == 1


def test_new_events_are_assessed_and_only_matches_are_sent(
    config, page, rules, fixed_clock
) -> None:
    database = Database(config.database_path)
    mistral = FakeMistral(rules=rules)
    telegram = FakeTelegram()
    url = str(config.sources[0].url)
    app, fetcher = build_app(config, database, {url: page}, mistral, telegram, fixed_clock)
    app.run()
    fetcher.pages[url] = Page(url=url, html=read_fixture("listing_new.html"))

    result = app.run()
    assert result.new_events == 2
    assert result.assessed_events == 2
    assert result.matched_events == 1
    assert result.notifications_sent == 1
    assert "Jazz Night" in telegram.sent[0][1]
    assert "Cooking Class" not in telegram.sent[0][1]

    third = app.run()
    assert third.assessed_events == 0
    assert third.notifications_sent == 0


def test_layout_change_repairs_stored_rules(config, page, rules, fixed_clock) -> None:
    database = Database(config.database_path)
    mistral = FakeMistral(rules=rules)
    telegram = FakeTelegram()
    url = str(config.sources[0].url)
    app, fetcher = build_app(config, database, {url: page}, mistral, telegram, fixed_clock)
    app.run()
    mistral.rules = ParseRules(
        item_selector=".show",
        title_selector=".name",
        start_selector="time",
        url_selector="a",
    )
    fetcher.pages[url] = Page(url=url, html=read_fixture("changed.html"))

    result = app.run()
    assert result.new_events == 1
    assert result.failures == []
    assert mistral.extract_calls == []
    assert database.get_rules(url)[1] == 2


def test_direct_extraction_is_fallback_when_repair_fails(
    config, page, rules, fixed_clock
) -> None:
    database = Database(config.database_path)
    mistral = FakeMistral(rules=rules)
    telegram = FakeTelegram()
    url = str(config.sources[0].url)
    app, fetcher = build_app(config, database, {url: page}, mistral, telegram, fixed_clock)
    app.run()
    mistral.rules = MistralError("Repair failed")
    mistral.raw_events = [
        make_raw(),
        make_raw(
            title="Improtheater Stuttgart",
            starts_at="2027-02-05T20:00:00+01:00",
            url="/events/impro",
        ),
        make_raw(
            title="Jazz Night",
            starts_at="2027-02-12T20:00:00+01:00",
            url="/events/jazz-night",
        ),
    ]
    fetcher.pages[url] = Page(url=url, html=read_fixture("changed.html"))

    result = app.run()
    assert result.new_events == 1
    assert result.matched_events == 1
    assert len(mistral.extract_calls) == 1
    assert mistral.generate_calls[-1]["previous_rules"] == rules
    assert "Jazz Night" in telegram.sent[0][1]


def test_source_failure_alerts_and_other_sources_continue(config, page, rules, fixed_clock) -> None:
    broken = make_source("https://broken.example/", "Broken source")
    config = config.model_copy(update={"sources": [broken, config.sources[0]]})
    database = Database(config.database_path)
    mistral = FakeMistral(rules=rules)
    telegram = FakeTelegram()
    pages = {
        str(broken.url): FetchError("HTTP 500"),
        str(config.sources[1].url): page,
    }
    app, _ = build_app(config, database, pages, mistral, telegram, fixed_clock)

    result = app.run()
    assert result.baseline_sources == 1
    assert len(result.failures) == 1
    assert result.notifications_sent == 1
    assert "Broken source" in telegram.sent[0][1]


def test_assessment_failure_is_retried(config, page, rules, fixed_clock) -> None:
    database = Database(config.database_path)
    mistral = FakeMistral(rules=rules)
    telegram = FakeTelegram()
    url = str(config.sources[0].url)
    app, fetcher = build_app(config, database, {url: page}, mistral, telegram, fixed_clock)
    app.run()
    fetcher.pages[url] = Page(url=url, html=read_fixture("listing_new.html"))
    mistral.assessment_error = MistralError("Temporarily unavailable")

    failed = app.run()
    assert failed.assessed_events == 0
    assert len(database.pending_events()) == 2
    assert "Event assessment" in telegram.sent[0][1]

    mistral.assessment_error = None
    recovered = app.run()
    assert recovered.assessed_events == 2
    assert recovered.matched_events == 1
    assert "Jazz Night" in telegram.sent[-1][1]


def test_telegram_failure_remains_in_outbox(config, page, rules, fixed_clock) -> None:
    database = Database(config.database_path)
    mistral = FakeMistral(rules=rules)
    telegram = FakeTelegram()
    url = str(config.sources[0].url)
    app, fetcher = build_app(config, database, {url: page}, mistral, telegram, fixed_clock)
    app.run()
    fetcher.pages[url] = Page(url=url, html=read_fixture("listing_new.html"))
    telegram.failures_remaining = 1

    failed = app.run()
    assert failed.notifications_pending == 1
    assert len(database.pending_notifications()) == 1

    recovered = app.run()
    assert recovered.notifications_sent == 1
    assert recovered.notifications_pending == 0
    assert len(telegram.attempts) == 2


def test_dry_run_does_not_send_or_mark_notifications(
    config, page, rules, fixed_clock
) -> None:
    database = Database(config.database_path)
    mistral = FakeMistral(rules=rules)
    telegram = FakeTelegram()
    url = str(config.sources[0].url)
    app, fetcher = build_app(
        config, database, {url: page}, mistral, telegram, fixed_clock, dry_run=True
    )
    app.run()
    fetcher.pages[url] = Page(url=url, html=read_fixture("listing_new.html"))

    result = app.run()
    assert len(result.dry_run_messages) == 1
    assert "Jazz Night" in result.dry_run_messages[0]
    assert telegram.attempts == []
    assert len(database.pending_notifications()) == 1

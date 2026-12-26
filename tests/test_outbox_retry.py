from event_scout.app import EventScout
from event_scout.database import Database
from event_scout.models import Page
from tests.helpers import FakeFetcher, FakeMistral, FakeTelegram, read_fixture


def test_new_events_do_not_overlap_a_pending_digest(config, page, rules, fixed_clock) -> None:
    database = Database(config.database_path)
    mistral = FakeMistral(
        rules=rules,
        matcher=lambda event: any(
            name in event.title.lower() for name in ("jazz", "blues")
        ),
    )
    telegram = FakeTelegram()
    url = str(config.sources[0].url)
    fetcher = FakeFetcher({url: page})
    app = EventScout(
        config=config,
        database=database,
        fetcher=fetcher,
        mistral=mistral,
        telegram=telegram,
        clock=lambda: fixed_clock,
    )
    app.run()
    fetcher.pages[url] = Page(url=url, html=read_fixture("listing_new.html"))
    telegram.failures_remaining = 1
    app.run()
    assert len(database.pending_notifications()) == 1

    additional = """
<article class="event">
  <h2 class="title">Blues Night</h2>
  <div class="date">Samstag13.02.202721:00 Uhr</div>
  <span class="category">Konzert</span>
  <p class="description">Live blues</p>
  <a class="details" href="/events/blues-night">Details</a>
</article>
"""
    html = read_fixture("listing_new.html").replace("</main>", additional + "</main>")
    fetcher.pages[url] = Page(url=url, html=html)
    result = app.run()

    assert result.new_events == 1
    assert result.matched_events == 2
    assert result.notifications_sent == 2
    assert len(telegram.sent) == 2
    assert "Jazz Night" in telegram.sent[0][1]
    assert "Blues Night" not in telegram.sent[0][1]
    assert "Blues Night" in telegram.sent[1][1]
    assert "Jazz Night" not in telegram.sent[1][1]

from datetime import UTC, datetime

import pytest

from event_scout.config import Config, SourceConfig
from event_scout.models import Page, ParseRules
from tests.helpers import make_rules, make_source, read_fixture


@pytest.fixture
def source() -> SourceConfig:
    return make_source()


@pytest.fixture
def rules() -> ParseRules:
    return make_rules()


@pytest.fixture
def page(source: SourceConfig) -> Page:
    return Page(url=str(source.url), html=read_fixture("listing.html"))


@pytest.fixture
def config(tmp_path, source: SourceConfig) -> Config:
    return Config(
        sources=[source],
        interest_rules="I am interested in jazz concerts",
        telegram_chat_id="12345",
        database_path=tmp_path / "event-scout.db",
        assessment_batch_size=2,
    )


@pytest.fixture
def fixed_clock() -> datetime:
    return datetime(2027, 1, 4, 8, 0, tzinfo=UTC)

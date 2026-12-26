from pathlib import Path

import pytest
from pydantic import ValidationError

from event_scout.config import Config, load_config, load_secrets
from tests.helpers import make_source


def test_example_config_loads() -> None:
    path = Path(__file__).parents[1] / "config.example.yaml"
    config = load_config(path)
    assert str(config.sources[0].url) == "https://merlinstuttgart.de/"
    assert config.telegram_chat_id == "123456789"
    assert config.timezone == "Europe/Berlin"


def test_duplicate_sources_are_rejected() -> None:
    source = make_source()
    with pytest.raises(ValidationError, match="unique"):
        Config(
            sources=[source, source],
            interest_rules="Jazz",
            telegram_chat_id="123",
        )


def test_unknown_config_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        Config(
            sources=[make_source()],
            interest_rules="Jazz",
            telegram_chat_id="123",
            unexpected=True,
        )


def test_invalid_timezone_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Config(
            sources=[make_source()],
            interest_rules="Jazz",
            telegram_chat_id="123",
            timezone="Mars/Olympus",
        )


def test_missing_secrets_are_named_without_values() -> None:
    with pytest.raises(ValueError) as error:
        load_secrets({})
    assert "MISTRAL_API_KEY" in str(error.value)
    assert "TELEGRAM_BOT_TOKEN" in str(error.value)


def test_secrets_are_loaded() -> None:
    secrets = load_secrets(
        {"MISTRAL_API_KEY": "mistral-test", "TELEGRAM_BOT_TOKEN": "telegram-test"}
    )
    assert secrets.mistral_api_key == "mistral-test"
    assert secrets.telegram_bot_token == "telegram-test"

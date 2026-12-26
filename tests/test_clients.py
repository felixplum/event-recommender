import json

import httpx
import pytest

from event_scout.http import FetchError, PageFetcher
from event_scout.mistral import MistralClient, MistralError
from event_scout.telegram import TelegramClient, TelegramError
from tests.helpers import make_event, make_rules


def response_with_json(payload: object, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=payload)


def mistral_response(payload: object) -> httpx.Response:
    return response_with_json({"choices": [{"message": {"content": json.dumps(payload)}}]})


def test_fetcher_retries_retryable_responses() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503)
        return httpx.Response(200, text="<html>ok</html>")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    fetcher = PageFetcher(10, client=client, sleeper=lambda _: None)
    page = fetcher.fetch("https://example.com/")
    assert page.html == "<html>ok</html>"
    assert calls == 2


def test_fetcher_does_not_retry_not_found() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    fetcher = PageFetcher(10, client=client, sleeper=lambda _: None)
    with pytest.raises(FetchError, match="HTTP 404"):
        fetcher.fetch("https://example.com/")
    assert calls == 1


def test_mistral_rules_request_uses_json_mode() -> None:
    rules = make_rules()
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["authorization"] = request.headers["Authorization"]
        seen["payload"] = json.loads(request.content)
        return mistral_response(rules.model_dump())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    mistral = MistralClient("test-key", "model-test", 10, 10_000, 100, client=client)
    generated = mistral.generate_parse_rules(
        "https://example.com/", "<html></html>", None, None
    )
    assert generated == rules
    assert seen["authorization"] == "Bearer test-key"
    assert seen["payload"]["response_format"] == {"type": "json_object"}
    assert seen["payload"]["model"] == "model-test"


def test_mistral_retries_rate_limits() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429)
        return mistral_response({"events": []})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    mistral = MistralClient(
        "test-key",
        "model-test",
        10,
        10_000,
        100,
        client=client,
        sleeper=lambda _: None,
    )
    assert mistral.extract_events("https://example.com/", "Example", "<html></html>") == []
    assert calls == 2


def test_mistral_rejects_mismatched_assessment_indexes() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return mistral_response(
            {"assessments": [{"index": 1, "match": True, "reason": "Wrong index"}]}
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    mistral = MistralClient("test-key", "model-test", 10, 10_000, 100, client=client)
    with pytest.raises(MistralError, match="indexes"):
        mistral.assess_events([make_event()], "Jazz")


def test_telegram_success_and_sanitized_error() -> None:
    def success(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["chat_id"] == "12345"
        assert payload["disable_web_page_preview"] is True
        return response_with_json({"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(success))
    telegram = TelegramClient("secret-token", 10, client=client)
    telegram.send_message("12345", "Digest")

    def failure(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="secret-token must not leak")

    client = httpx.Client(transport=httpx.MockTransport(failure))
    telegram = TelegramClient("secret-token", 10, client=client)
    with pytest.raises(TelegramError) as error:
        telegram.send_message("12345", "Digest")
    assert "secret-token" not in str(error.value)
    assert "must not leak" not in str(error.value)

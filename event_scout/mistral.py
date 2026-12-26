import json
import time
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import ValidationError

from event_scout.http import retryable_status
from event_scout.models import Assessment, Event, ParseRules, RawEvent
from event_scout.prompts import ASSESSMENT_PROMPT, EXTRACTION_PROMPT, PARSE_RULES_PROMPT


class MistralError(Exception):
    pass


class MistralClient:
    def __init__(
        self,
        api_key: str,
        model: str,
        timeout_seconds: float,
        max_html_chars: int,
        max_events: int,
        max_attempts: int = 3,
        client: httpx.Client | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        base_url: str = "https://api.mistral.ai/v1",
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._timeout = timeout_seconds
        self._max_html_chars = max_html_chars
        self._max_events = max_events
        self._max_attempts = max_attempts
        self._client = client or httpx.Client(timeout=timeout_seconds)
        self._sleeper = sleeper
        self._base_url = base_url.rstrip("/")

    def generate_parse_rules(
        self,
        source_url: str,
        html: str,
        previous_rules: ParseRules | None,
        error: str | None,
    ) -> ParseRules:
        context = {
            "source_url": source_url,
            "previous_rules": previous_rules.model_dump() if previous_rules else None,
            "previous_error": error,
            "html": self._limited_html(html),
        }
        payload = self._complete_json(PARSE_RULES_PROMPT, json.dumps(context))
        try:
            return ParseRules.model_validate(payload)
        except ValidationError:
            raise MistralError("Mistral returned invalid parsing rules") from None

    def extract_events(self, source_url: str, source_name: str, html: str) -> list[RawEvent]:
        context = {
            "source_url": source_url,
            "source_name": source_name,
            "max_events": self._max_events,
            "html": self._limited_html(html),
        }
        payload = self._complete_json(EXTRACTION_PROMPT, json.dumps(context))
        try:
            raw_events = [RawEvent.model_validate(item) for item in payload["events"]]
        except (KeyError, TypeError, ValidationError):
            raise MistralError("Mistral returned an invalid event extraction") from None
        if len(raw_events) > self._max_events:
            raise MistralError("Mistral returned too many events")
        return raw_events

    def assess_events(self, events: list[Event], interest_rules: str) -> list[Assessment]:
        if not events:
            return []
        context = {
            "interest_rules": interest_rules,
            "events": [
                {
                    "index": index,
                    "title": event.title,
                    "starts_at": event.starts_at.isoformat(),
                    "url": event.url,
                    "description": event.description,
                    "category": event.category,
                }
                for index, event in enumerate(events)
            ],
        }
        payload = self._complete_json(ASSESSMENT_PROMPT, json.dumps(context))
        try:
            assessments = [
                Assessment.model_validate(item) for item in payload["assessments"]
            ]
        except (KeyError, TypeError, ValidationError):
            raise MistralError("Mistral returned invalid assessments") from None
        indexes = [assessment.index for assessment in assessments]
        if sorted(indexes) != list(range(len(events))):
            raise MistralError("Mistral assessment indexes do not match the supplied events")
        return sorted(assessments, key=lambda assessment: assessment.index)

    def _complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        request = {
            "model": self._model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        last_error = "unknown error"
        attempts_made = 0
        for attempt in range(self._max_attempts):
            attempts_made = attempt + 1
            try:
                response = self._client.post(
                    f"{self._base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json=request,
                    timeout=self._timeout,
                )
            except httpx.HTTPError:
                last_error = "network error"
            else:
                if response.status_code == 200:
                    return self._decode_response(response)
                last_error = f"HTTP {response.status_code}"
                if not retryable_status(response.status_code):
                    break
            if attempt + 1 < self._max_attempts:
                self._sleeper(0.5 * (2**attempt))
        raise MistralError(f"Mistral API failed after {attempts_made} attempts: {last_error}")

    def _limited_html(self, html: str) -> str:
        if len(html) > self._max_html_chars:
            raise MistralError(
                f"HTML length {len(html)} exceeds the configured limit {self._max_html_chars}"
            )
        return html

    def _decode_response(self, response: httpx.Response) -> dict[str, Any]:
        try:
            content = response.json()["choices"][0]["message"]["content"]
            if isinstance(content, list):
                content = "".join(
                    part.get("text", "") for part in content if part.get("type") == "text"
                )
            payload = json.loads(content)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise MistralError("Mistral API returned an invalid JSON response") from None
        if not isinstance(payload, dict):
            raise MistralError("Mistral API returned a non-object JSON response")
        return payload

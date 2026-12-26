from collections.abc import Callable
from datetime import UTC, datetime
from hashlib import sha256
from zoneinfo import ZoneInfo

from event_scout.config import Config, SourceConfig
from event_scout.database import Database
from event_scout.digest import build_digest_chunks, build_failure_alert
from event_scout.http import FetchError, PageFetcher
from event_scout.mistral import MistralClient, MistralError
from event_scout.models import Event, Page, RunResult
from event_scout.parsing import EventParser, ParseError
from event_scout.telegram import TelegramClient, TelegramError


class EventScout:
    def __init__(
        self,
        config: Config,
        database: Database,
        fetcher: PageFetcher,
        mistral: MistralClient,
        telegram: TelegramClient,
        clock: Callable[[], datetime] | None = None,
        dry_run: bool = False,
    ) -> None:
        self._config = config
        self._database = database
        self._fetcher = fetcher
        self._mistral = mistral
        self._telegram = telegram
        self._clock = clock or (lambda: datetime.now(UTC))
        self._dry_run = dry_run
        self._parser = EventParser(config.timezone, config.max_events_per_source)

    def run(self) -> RunResult:
        now = self._clock()
        now_iso = now.isoformat()
        run_date = now.astimezone(ZoneInfo(self._config.timezone)).date().isoformat()
        result = RunResult()
        for source in self._config.sources:
            if not source.enabled:
                continue
            try:
                page = self._fetcher.fetch(str(source.url))
                events = self._events_for_source(source, page)
                stored = self._database.store_events(source, events, now_iso)
            except (FetchError, ParseError, MistralError) as error:
                message = f"{source.name}: {error}"
                result.failures.append(message)
                self._database.record_error(source, message)
            else:
                if stored.baseline:
                    result.baseline_sources += 1
                result.new_events += stored.new_events

        pending = self._database.pending_events()
        unassessed = [stored for stored in pending if stored.assessment_match is None]
        for start in range(0, len(unassessed), self._config.assessment_batch_size):
            batch = unassessed[start : start + self._config.assessment_batch_size]
            try:
                assessments = self._mistral.assess_events(
                    [stored.event for stored in batch],
                    self._config.interest_rules,
                )
            except MistralError as error:
                result.failures.append(f"Event assessment: {error}")
                continue
            self._database.store_assessments(
                [
                    (batch[assessment.index].event.fingerprint, assessment)
                    for assessment in assessments
                ],
                now_iso,
            )
            result.assessed_events += len(assessments)

        matched = self._database.matched_pending_events()
        result.matched_events = len(matched)
        pending_notifications = self._database.pending_notifications()
        covered = {
            fingerprint
            for notification in pending_notifications
            if notification.kind == "digest"
            for fingerprint in notification.event_fingerprints
        }
        uncovered = [
            stored for stored in matched if stored.event.fingerprint not in covered
        ]
        for payload, events in build_digest_chunks(uncovered):
            fingerprints = [stored.event.fingerprint for stored in events]
            dedupe_key = sha256("\0".join(sorted(fingerprints)).encode()).hexdigest()
            self._database.queue_notification(
                dedupe_key=dedupe_key,
                kind="digest",
                payload=payload,
                event_fingerprints=fingerprints,
                now=now_iso,
            )

        if result.failures:
            payload = build_failure_alert(run_date, result.failures)
            dedupe_key = sha256(payload.encode()).hexdigest()
            self._database.queue_notification(
                dedupe_key=dedupe_key,
                kind="failure",
                payload=payload,
                event_fingerprints=[],
                now=now_iso,
            )

        pending_notifications = self._database.pending_notifications()
        for notification in pending_notifications:
            if self._dry_run:
                result.dry_run_messages.append(notification.payload)
                continue
            try:
                self._telegram.send_message(self._config.telegram_chat_id, notification.payload)
            except TelegramError as error:
                result.failures.append(f"Telegram delivery: {error}")
                continue
            self._database.mark_notification_sent(notification.id, now_iso)
            result.notifications_sent += 1

        result.notifications_pending = len(pending_notifications) - result.notifications_sent
        result.failures = list(dict.fromkeys(result.failures))
        return result

    def _events_for_source(self, source: SourceConfig, page: Page) -> list[Event]:
        rules, _ = self._database.get_rules(str(source.url))
        deterministic_error = "No stored parsing rules"
        if rules is not None:
            try:
                return self._parser.parse(page, source, rules)
            except ParseError as error:
                deterministic_error = str(error)
        try:
            candidate = self._mistral.generate_parse_rules(
                source_url=str(source.url),
                html=page.html,
                previous_rules=rules,
                error=deterministic_error,
            )
            events = self._parser.parse(page, source, candidate)
        except (MistralError, ParseError) as repair_error:
            try:
                raw_events = self._mistral.extract_events(
                    source_url=str(source.url),
                    source_name=source.name,
                    html=page.html,
                )
                return self._parser.from_raw(page, source, raw_events)
            except (MistralError, ParseError) as extraction_error:
                raise ParseError(
                    f"Parser repair failed: {repair_error}; "
                    f"direct extraction failed: {extraction_error}"
                ) from None
        self._database.save_rules(source, candidate)
        return events

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from event_scout.config import SourceConfig
from event_scout.models import (
    Assessment,
    Event,
    Notification,
    ParseRules,
    SourceStoreResult,
    StoredEvent,
)


class Database:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS sources (
                    source_key TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    url TEXT NOT NULL,
                    baseline_complete INTEGER NOT NULL DEFAULT 0,
                    rules_json TEXT,
                    rules_version INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    last_success_at TEXT
                );

                CREATE TABLE IF NOT EXISTS events (
                    fingerprint TEXT PRIMARY KEY,
                    source_key TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    title TEXT NOT NULL,
                    starts_at TEXT NOT NULL,
                    url TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    category TEXT,
                    baseline INTEGER NOT NULL DEFAULT 0,
                    assessment_match INTEGER,
                    assessment_reason TEXT,
                    dismissed_at TEXT,
                    notified_at TEXT,
                    first_seen_at TEXT NOT NULL,
                    FOREIGN KEY(source_key) REFERENCES sources(source_key)
                );

                CREATE INDEX IF NOT EXISTS events_pending_idx
                ON events(baseline, assessment_match, dismissed_at, notified_at);

                CREATE TABLE IF NOT EXISTS notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dedupe_key TEXT NOT NULL UNIQUE,
                    kind TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    event_fingerprints_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    sent_at TEXT
                );

                CREATE INDEX IF NOT EXISTS notifications_status_idx
                ON notifications(status, id);
                """
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self._path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def get_rules(self, source_key: str) -> tuple[ParseRules | None, int]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT rules_json, rules_version FROM sources WHERE source_key = ?",
                (source_key,),
            ).fetchone()
        if row is None or row["rules_json"] is None:
            return None, 0
        return ParseRules.model_validate_json(row["rules_json"]), row["rules_version"]

    def save_rules(self, source: SourceConfig, rules: ParseRules) -> None:
        with self._connect() as connection:
            self._register_source(connection, source)
            connection.execute(
                """
                UPDATE sources
                SET rules_json = ?, rules_version = rules_version + 1, last_error = NULL
                WHERE source_key = ?
                """,
                (rules.model_dump_json(), str(source.url)),
            )

    def record_error(self, source: SourceConfig, error: str) -> None:
        with self._connect() as connection:
            self._register_source(connection, source)
            connection.execute(
                "UPDATE sources SET last_error = ? WHERE source_key = ?",
                (error[:2_000], str(source.url)),
            )

    def store_events(
        self,
        source: SourceConfig,
        events: list[Event],
        now: str,
    ) -> SourceStoreResult:
        with self._connect() as connection:
            self._register_source(connection, source)
            row = connection.execute(
                "SELECT baseline_complete FROM sources WHERE source_key = ?",
                (str(source.url),),
            ).fetchone()
            baseline = not bool(row["baseline_complete"])
            new_events = 0
            for event in events:
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO events (
                        fingerprint, source_key, source_name, source_url, title, starts_at,
                        url, description, category, baseline, dismissed_at, first_seen_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event.fingerprint,
                        event.source_key,
                        event.source_name,
                        event.source_url,
                        event.title,
                        event.starts_at.isoformat(),
                        event.url,
                        event.description,
                        event.category,
                        int(baseline),
                        now if baseline else None,
                        now,
                    ),
                )
                if not baseline and cursor.rowcount == 1:
                    new_events += 1
            connection.execute(
                """
                UPDATE sources
                SET baseline_complete = 1, last_error = NULL, last_success_at = ?
                WHERE source_key = ?
                """,
                (now, str(source.url)),
            )
        return SourceStoreResult(baseline=baseline, new_events=new_events)

    def pending_events(self) -> list[StoredEvent]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM events
                WHERE baseline = 0 AND dismissed_at IS NULL AND notified_at IS NULL
                ORDER BY starts_at, fingerprint
                """
            ).fetchall()
        return [self._stored_event(row) for row in rows]

    def store_assessments(
        self,
        assessments: list[tuple[str, Assessment]],
        now: str,
    ) -> None:
        with self._connect() as connection:
            for fingerprint, assessment in assessments:
                connection.execute(
                    """
                    UPDATE events
                    SET assessment_match = ?, assessment_reason = ?, dismissed_at = ?
                    WHERE fingerprint = ?
                    """,
                    (
                        int(assessment.match),
                        assessment.reason,
                        None if assessment.match else now,
                        fingerprint,
                    ),
                )

    def matched_pending_events(self) -> list[StoredEvent]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM events
                WHERE baseline = 0 AND assessment_match = 1
                  AND dismissed_at IS NULL AND notified_at IS NULL
                ORDER BY starts_at, fingerprint
                """
            ).fetchall()
        return [self._stored_event(row) for row in rows]

    def queue_notification(
        self,
        dedupe_key: str,
        kind: str,
        payload: str,
        event_fingerprints: list[str],
        now: str,
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO notifications (
                    dedupe_key, kind, payload, event_fingerprints_json, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    dedupe_key,
                    kind,
                    payload,
                    json.dumps(event_fingerprints),
                    now,
                ),
            )

    def pending_notifications(self) -> list[Notification]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM notifications WHERE status = 'pending' ORDER BY id"
            ).fetchall()
        return [self._notification(row) for row in rows]

    def mark_notification_sent(self, notification_id: int, now: str) -> None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT event_fingerprints_json FROM notifications WHERE id = ?",
                (notification_id,),
            ).fetchone()
            if row is None:
                return
            fingerprints = json.loads(row["event_fingerprints_json"])
            connection.executemany(
                "UPDATE events SET notified_at = ? WHERE fingerprint = ?",
                [(now, fingerprint) for fingerprint in fingerprints],
            )
            connection.execute(
                "UPDATE notifications SET status = 'sent', sent_at = ? WHERE id = ?",
                (now, notification_id),
            )

    def _register_source(self, connection: sqlite3.Connection, source: SourceConfig) -> None:
        connection.execute(
            """
            INSERT INTO sources (source_key, name, url) VALUES (?, ?, ?)
            ON CONFLICT(source_key) DO UPDATE SET name = excluded.name, url = excluded.url
            """,
            (str(source.url), source.name, str(source.url)),
        )

    def _stored_event(self, row: sqlite3.Row) -> StoredEvent:
        event = Event(
            source_key=row["source_key"],
            source_name=row["source_name"],
            source_url=row["source_url"],
            title=row["title"],
            starts_at=datetime.fromisoformat(row["starts_at"]),
            url=row["url"],
            description=row["description"],
            category=row["category"],
        )
        match = row["assessment_match"]
        return StoredEvent(
            event=event,
            assessment_match=None if match is None else bool(match),
            assessment_reason=row["assessment_reason"],
        )

    def _notification(self, row: sqlite3.Row) -> Notification:
        return Notification(
            id=row["id"],
            dedupe_key=row["dedupe_key"],
            kind=row["kind"],
            payload=row["payload"],
            event_fingerprints=tuple(json.loads(row["event_fingerprints_json"])),
            status=row["status"],
        )

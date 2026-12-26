import argparse
import json
import logging
from collections.abc import Sequence
from pathlib import Path

import httpx

from event_scout.app import EventScout
from event_scout.config import load_config, load_secrets
from event_scout.database import Database
from event_scout.http import PageFetcher
from event_scout.mistral import MistralClient
from event_scout.telegram import TelegramClient


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="event-scout")
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("/etc/event-scout/config.yaml"),
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    try:
        config = load_config(args.config)
        secrets = load_secrets()
        database = Database(config.database_path)
    except (OSError, ValueError) as error:
        parser.exit(2, f"Configuration error: {error}\n")

    with httpx.Client() as client:
        fetcher = PageFetcher(
            timeout_seconds=config.request_timeout_seconds,
            max_attempts=config.max_http_attempts,
            client=client,
        )
        mistral = MistralClient(
            api_key=secrets.mistral_api_key,
            model=config.model,
            timeout_seconds=config.request_timeout_seconds,
            max_html_chars=config.max_html_chars,
            max_events=config.max_events_per_source,
            max_attempts=config.max_http_attempts,
            client=client,
        )
        telegram = TelegramClient(
            bot_token=secrets.telegram_bot_token,
            timeout_seconds=config.request_timeout_seconds,
            client=client,
        )
        result = EventScout(
            config=config,
            database=database,
            fetcher=fetcher,
            mistral=mistral,
            telegram=telegram,
            dry_run=args.dry_run,
        ).run()
    print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))
    return 1 if result.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

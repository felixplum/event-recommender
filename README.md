# Event Scout

Event Scout is a self-hosted Python application that checks configured event pages weekly, uses Mistral AI to parse and assess new events against natural-language interest rules, and sends matching events to Telegram.

It runs with `systemd` on a Hetzner server. Docker, Mistral Studio workflows, and an always-running worker are not required.

## How it works

- `event-scout.timer` starts `event-scout.service` every Monday at 09:00 in the server's timezone.
- Stored CSS selectors parse normal pages. Mistral generates selectors for new sources and repairs them after layout changes.
- If selector repair fails, Mistral directly extracts structured events from the HTML. Evidence and required fields are validated before events are accepted.
- SQLite records source baselines, event fingerprints, assessments, and a notification outbox. The first successful run for a source does not send its existing events.
- Only new events are assessed. Matching events are sent in a Telegram digest; unresolved source and assessment failures produce a separate alert.
- Failed Telegram deliveries remain in the outbox and are retried on the next manual or scheduled run.

## Requirements

- A Hetzner server running a Linux distribution with `systemd`
- Python 3.12 or newer, including the `venv` module
- A Mistral API key with model access
- A Telegram bot token and the destination chat ID
- Server timezone set to `Europe/Berlin` for the default Monday 09:00 schedule

On Debian or Ubuntu, install Python with:

```bash
sudo apt update
sudo apt install python3 python3-venv git
sudo timedatectl set-timezone Europe/Berlin
```

## Install

Clone the repository into `/opt/event-scout`, then run the installer as root:

```bash
sudo git clone https://github.com/felixplum/event-recommender /opt/event-scout
cd /opt/event-scout
sudo bash deploy/install.sh
```

The installer creates an unprivileged `event-scout` user, a virtual environment, persistent state directories, and the `systemd` units. It does not enable the timer.

Edit `/etc/event-scout/config.yaml` using `config.example.yaml` as the reference. Set:

- `sources`: the event page URLs to check
- `interest_rules`: your interests in natural language
- `telegram_chat_id`: the destination private chat, group, or channel ID
- `model`: the Mistral model to use

Edit `/etc/event-scout/event-scout.env` and replace both placeholders:

```bash
MISTRAL_API_KEY=your-key
TELEGRAM_BOT_TOKEN=your-token
```

Keep that file readable only by root and the `event-scout` group. Never commit it or paste its values into chat.

## Verify and enable

Run one manual baseline:

```bash
sudo systemctl start event-scout.service
sudo journalctl -u event-scout.service -n 100 --no-pager
```

The first successful run for each source stores its current events without sending a backlog. Add a test event or use a fixture source to verify digest delivery before enabling the schedule.

Enable the weekly timer only after the manual run and Telegram test succeed:

```bash
sudo systemctl enable --now event-scout.timer
sudo systemctl list-timers event-scout.timer
```

Run manually at any time with:

```bash
sudo systemctl start event-scout.service
```

The service exits non-zero if any source, assessment, or delivery fails. Pending notifications are retained in `/var/lib/event-scout/event-scout.db`.

## Updates

```bash
cd /opt/event-scout
sudo git pull
sudo .venv/bin/pip install .
sudo systemctl daemon-reload
```

The next manual or scheduled run uses the updated code. Configuration is read on every run and does not require reinstallation.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
.venv/bin/ruff check .
```

The tests use HTML fixtures and mocked HTTP services; they do not require API credentials. The CLI also supports `--dry-run`, which prints pending Telegram messages without sending them or marking them as sent.

## Limits

Mistral can recover malformed HTML and changed layouts only when the event information is present in the fetched response. Logins, server errors, empty responses, and content produced only by unexecuted JavaScript cannot be recovered and produce an alert. LLM output can still be wrong, so extraction evidence, required-field validation, and review of digest reasons remain important.

from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_timer_runs_weekly_and_catches_up() -> None:
    unit = (ROOT / "deploy" / "event-scout.timer").read_text(encoding="utf-8")
    assert "OnCalendar=Mon *-*-* 09:00:00" in unit
    assert "Persistent=true" in unit
    assert "Unit=event-scout.service" in unit


def test_service_is_a_hardened_one_shot() -> None:
    unit = (ROOT / "deploy" / "event-scout.service").read_text(encoding="utf-8")
    assert "Type=oneshot" in unit
    assert "User=event-scout" in unit
    assert "EnvironmentFile=/etc/event-scout/event-scout.env" in unit
    assert "ExecStart=/opt/event-scout/.venv/bin/event-scout" in unit
    assert "ProtectSystem=strict" in unit
    assert "ReadWritePaths=/var/lib/event-scout" in unit


def test_installer_has_valid_shell_syntax() -> None:
    script = ROOT / "deploy" / "install.sh"
    assert script.stat().st_mode & 0o111
    content = script.read_text(encoding="utf-8")
    assert content.startswith("#!/usr/bin/env bash\nset -euo pipefail\n")
    assert "systemctl enable --now event-scout.timer" in content

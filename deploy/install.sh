#!/usr/bin/env bash
set -euo pipefail

APP_DIR=/opt/event-scout
CONFIG_DIR=/etc/event-scout
STATE_DIR=/var/lib/event-scout

if [[ ${EUID} -ne 0 ]]; then
    echo "Run this installer with sudo." >&2
    exit 1
fi

if [[ ! -f "${APP_DIR}/pyproject.toml" ]]; then
    echo "Clone the repository into ${APP_DIR} before running this installer." >&2
    exit 1
fi

if ! id event-scout >/dev/null 2>&1; then
    useradd --system --home-dir "${STATE_DIR}" --shell /usr/sbin/nologin event-scout
fi

install -d -o root -g event-scout -m 750 "${CONFIG_DIR}"
install -d -o event-scout -g event-scout -m 750 "${STATE_DIR}"
python3 -m venv "${APP_DIR}/.venv"
"${APP_DIR}/.venv/bin/pip" install --upgrade pip
"${APP_DIR}/.venv/bin/pip" install "${APP_DIR}"

if [[ ! -f "${CONFIG_DIR}/config.yaml" ]]; then
    install -o root -g event-scout -m 640 "${APP_DIR}/config.example.yaml" "${CONFIG_DIR}/config.yaml"
fi
if [[ ! -f "${CONFIG_DIR}/event-scout.env" ]]; then
    install -o root -g event-scout -m 640 "${APP_DIR}/deploy/event-scout.env.example" "${CONFIG_DIR}/event-scout.env"
fi

install -o root -g root -m 644 "${APP_DIR}/deploy/event-scout.service" /etc/systemd/system/event-scout.service
install -o root -g root -m 644 "${APP_DIR}/deploy/event-scout.timer" /etc/systemd/system/event-scout.timer
systemctl daemon-reload

cat <<EOF
Event Scout is installed. Before enabling the timer:
1. Edit ${CONFIG_DIR}/config.yaml.
2. Replace both placeholders in ${CONFIG_DIR}/event-scout.env.
3. Run: systemctl start event-scout.service
4. Check: journalctl -u event-scout.service
5. Enable the weekly timer: systemctl enable --now event-scout.timer
EOF

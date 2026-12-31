#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_NAME="lutron-bridge.service"
USER_NAME="$(whoami)"

echo "=== Installing Lutron LEAP Bridge in ${APP_DIR} ==="
python3.11 -m venv "${APP_DIR}/venv"
"${APP_DIR}/venv/bin/pip" install --upgrade pip
"${APP_DIR}/venv/bin/pip" install -r "${APP_DIR}/requirements.txt"

if [ ! -f "${APP_DIR}/lutron_secrets.json" ]; then
  echo ""
  echo "No lutron_secrets.json found. Starting one-time Lutron Bridge pairing..."
  "${APP_DIR}/venv/bin/python" "${APP_DIR}/pair_lutron.py"
fi

sudo tee "/etc/systemd/system/${SERVICE_NAME}" > /dev/null <<UNIT
[Unit]
Description=Lutron Caseta LEAP Local Bridge for SmartThings
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${USER_NAME}
WorkingDirectory=${APP_DIR}
ExecStart=${APP_DIR}/venv/bin/python ${APP_DIR}/bridge.py
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
UNIT

sudo systemctl daemon-reload
sudo systemctl enable "${SERVICE_NAME}"
sudo systemctl restart "${SERVICE_NAME}"

echo "=== Done! Checking service status ==="
sudo systemctl status "${SERVICE_NAME}" --no-pager

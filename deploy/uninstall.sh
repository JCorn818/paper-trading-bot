#!/usr/bin/env bash
# Stops and removes the background services. Your data/ folder is NOT touched.
set -euo pipefail

for service in paper-trader paper-dashboard; do
  if [ -f "/etc/systemd/system/$service.service" ]; then
    sudo systemctl disable --now "$service" || true
    sudo rm -f "/etc/systemd/system/$service.service"
  fi
done

sudo systemctl daemon-reload
echo "Removed. Your paper accounts in the data/ folder are still there."

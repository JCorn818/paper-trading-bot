#!/usr/bin/env bash
# Sets up the paper day trader as a background service on a Linux machine that
# uses systemd (Ubuntu, Debian, Raspberry Pi OS). Run it WITHOUT sudo from
# inside the repo:   bash deploy/install.sh
# Options: --dry-run (show what it would do), --no-dashboard, --skip-tests
set -euo pipefail

DRY_RUN=0
WITH_DASHBOARD=1
RUN_TESTS=1

for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    --no-dashboard) WITH_DASHBOARD=0 ;;
    --skip-tests) RUN_TESTS=0 ;;
    -h|--help) sed -n '2,5p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg"; exit 1 ;;
  esac
done

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_USER="$(id -un)"

run() {
  if [ "$DRY_RUN" -eq 1 ]; then echo "[dry-run] $*"; else "$@"; fi
}

if [ "$(id -u)" -eq 0 ]; then
  echo "Please run this as your normal user, without sudo. It asks for sudo only when needed."
  exit 1
fi

case "$APP_DIR" in
  *" "*) echo "The folder path contains a space ($APP_DIR). Move the repo somewhere without spaces."; exit 1 ;;
esac

if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "Python 3.10 or newer is required. On Ubuntu/Debian: sudo apt update && sudo apt install -y python3 python3-venv python3-pip"
  exit 1
fi

if ! command -v systemctl >/dev/null 2>&1; then
  echo "systemd was not found. Use deploy/run_forever.sh inside tmux instead (see deploy/README.md)."
  exit 1
fi

echo "==> Setting up Python environment in $APP_DIR/.venv"
if ! run python3 -m venv "$APP_DIR/.venv"; then
  echo "Could not create a virtual environment. On Ubuntu/Debian try: sudo apt install -y python3-venv"
  exit 1
fi
run "$APP_DIR/.venv/bin/pip" install --quiet --upgrade pip
run "$APP_DIR/.venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"

if [ "$RUN_TESTS" -eq 1 ]; then
  echo "==> Running the test suite"
  (cd "$APP_DIR" && run "$APP_DIR/.venv/bin/python" -m pytest -q)
fi

ENV_FILE="$APP_DIR/deploy/trader.env"
if [ ! -f "$ENV_FILE" ]; then
  echo "==> Creating $ENV_FILE (edit it to change what runs)"
  run cp "$APP_DIR/deploy/trader.env.example" "$ENV_FILE"
  run chmod 600 "$ENV_FILE"
fi

render() {  # render <template> <output>
  sed -e "s|__USER__|$RUN_USER|g" -e "s|__APP_DIR__|$APP_DIR|g" "$1" > "$2"
}

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
SERVICES="paper-trader"
[ "$WITH_DASHBOARD" -eq 1 ] && SERVICES="$SERVICES paper-dashboard"

for service in $SERVICES; do
  render "$APP_DIR/deploy/$service.service.template" "$TMP/$service.service"
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "----- $service.service would contain -----"
    cat "$TMP/$service.service"
    echo "------------------------------------------"
  fi
  echo "==> Installing $service (needs sudo)"
  run sudo install -m 644 "$TMP/$service.service" "/etc/systemd/system/$service.service"
done

run sudo systemctl daemon-reload
for service in $SERVICES; do
  run sudo systemctl enable --now "$service"
done

cat <<MSG

Done. The day trader now runs in the background, starts on boot, and restarts itself if it crashes.

  Is it running?     sudo systemctl status paper-trader
  Watch it live:     journalctl -u paper-trader -f          (Ctrl+C to stop watching)
  Change settings:   edit deploy/trader.env, then: sudo systemctl restart paper-trader
  Stop it:           sudo systemctl stop paper-trader
  Dashboard:         see "Viewing the dashboard" in deploy/README.md

It trades paper money only, and only while the US market is open.
MSG

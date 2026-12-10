#!/usr/bin/env bash
# Copies the paper accounts (the data/ folder) into a dated archive and keeps
# the newest 14. Run it by hand, or once a day with cron (see deploy/README.md).
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${BACKUP_DIR:-$HOME/paper-trader-backups}"

if [ ! -d "$APP_DIR/data" ]; then
  echo "Nothing to back up yet: $APP_DIR/data does not exist."
  exit 0
fi

mkdir -p "$DEST"
FILE="$DEST/data-$(date +%Y%m%d-%H%M).tar.gz"
tar -czf "$FILE" -C "$APP_DIR" data
echo "Saved $FILE"

# Delete all but the newest 14 archives.
ls -1t "$DEST"/data-*.tar.gz 2>/dev/null | tail -n +15 | while read -r old; do rm -f -- "$old"; done

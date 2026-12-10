#!/usr/bin/env bash
# Runs the day trader and restarts it if it stops. Works on any machine with
# bash (Linux, Mac, Windows WSL), no systemd needed. Run it inside tmux or
# screen so it keeps going after you close the window:
#   tmux new -s trader
#   bash deploy/run_forever.sh --compare-cap 10
# Detach with Ctrl+B then D. Reattach with: tmux attach -t trader
set -u
cd "$(dirname "${BASH_SOURCE[0]}")/.."

PYTHON=".venv/bin/python"
[ -x "$PYTHON" ] || PYTHON="python3"

trap 'echo "Stopping."; exit 0' INT TERM

while true; do
  "$PYTHON" -u -m bot.day_trader "$@"
  echo "Day trader exited (code $?). Restarting in 30 seconds. Press Ctrl+C to stop."
  sleep 30
done

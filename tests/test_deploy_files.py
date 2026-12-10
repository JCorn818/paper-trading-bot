from pathlib import Path
import re
import shutil
import subprocess

from bot.day_trader import build_parser

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"


def trader_args_lines(commented):
    lines = (DEPLOY / "trader.env.example").read_text().splitlines()
    pattern = r"^#TRADER_ARGS=(.*)$" if commented else r"^TRADER_ARGS=(.*)$"
    return [m.group(1) for line in lines if (m := re.match(pattern, line))]


def test_example_settings_are_valid_trader_options():
    active = trader_args_lines(commented=False)
    alternatives = trader_args_lines(commented=True)

    assert len(active) == 1
    assert alternatives  # the documented alternatives exist

    for value in active + alternatives:
        # systemd removes the surrounding quotes, then splits on whitespace.
        args = value.strip().strip('"').split()
        build_parser().parse_args(args)  # raises SystemExit if an option is wrong


def test_trader_service_restarts_and_stops_cleanly():
    unit = (DEPLOY / "paper-trader.service.template").read_text()

    assert "-m bot.day_trader $TRADER_ARGS" in unit
    assert "Restart=always" in unit
    assert "KillSignal=SIGINT" in unit
    assert "__USER__" in unit and "__APP_DIR__" in unit
    assert "EnvironmentFile=-__APP_DIR__/deploy/trader.env" in unit


def test_dashboard_service_is_only_reachable_from_the_machine_itself():
    unit = (DEPLOY / "paper-dashboard.service.template").read_text()

    assert "--server.address 127.0.0.1" in unit
    assert "0.0.0.0" not in unit.replace("Do not change this to 0.0.0.0", "")


def test_shell_scripts_have_valid_syntax():
    if shutil.which("bash") is None:
        return

    for script in DEPLOY.glob("*.sh"):
        result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)

        assert result.returncode == 0, f"{script.name}: {result.stderr}"


def test_secrets_and_data_are_not_committed():
    ignored = (ROOT / ".gitignore").read_text().splitlines()

    assert "deploy/trader.env" in ignored
    assert "data/" in ignored

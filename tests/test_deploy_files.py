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


# ----------------------------- Windows files -----------------------------

WINDOWS = DEPLOY / "windows"


def test_windows_default_settings_are_valid_trader_options():
    text = (WINDOWS / "trader_args.example.txt").read_text().strip()

    build_parser().parse_args(text.split())


def test_windows_batch_file_runs_the_trader_and_logs():
    text = (WINDOWS / "run_trader.bat").read_text()

    assert "-m bot.day_trader %TRADER_ARGS%" in text
    assert '--log-file "data\\logs\\day_trader.log"' in text
    assert "goto loop" in text  # restarts itself
    assert "trader_args.example.txt" in text


def test_windows_dashboard_is_only_reachable_from_this_pc():
    text = (WINDOWS / "open_dashboard.bat").read_text()

    assert "--server.address 127.0.0.1" in text
    assert "0.0.0.0" not in text


def test_windows_installer_registers_a_logon_task_and_has_a_dry_run():
    text = (WINDOWS / "install.ps1").read_text()

    assert "Register-ScheduledTask" in text
    assert "-AtLogOn" in text
    assert "[switch]$DryRun" in text
    assert "global:LASTEXITCODE" in text
    assert (WINDOWS / "uninstall.ps1").exists() and (WINDOWS / "backup.ps1").exists()


def test_windows_settings_file_is_not_committed():
    ignored = (ROOT / ".gitignore").read_text().splitlines()

    assert "deploy/windows/trader_args.txt" in ignored

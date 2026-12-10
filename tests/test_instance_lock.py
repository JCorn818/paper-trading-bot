from datetime import datetime, timedelta, timezone
import json
import os
import subprocess
import sys

import pytest

from bot.instance_lock import InstanceLock, LockHeldError, lock_holder

NOW = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)


LIVE_OTHER_PID = os.getppid()  # our parent process: alive and not us


def dead_pid():
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    return process.pid


def write_other(path, beat, pid=LIVE_OTHER_PID):
    path.write_text(json.dumps({"pid": pid, "started": beat.isoformat(), "beat": beat.isoformat()}))


def test_acquire_beat_release(tmp_path):
    path = tmp_path / "x.lock"
    lock = InstanceLock(path)
    lock.acquire(NOW)

    assert lock_holder(path, NOW)["pid"] == os.getpid()

    lock.beat(NOW + timedelta(seconds=30))
    assert lock_holder(path, NOW + timedelta(seconds=40)) is not None

    lock.release()
    assert not path.exists()


def test_second_instance_is_refused_while_first_is_alive(tmp_path):
    path = tmp_path / "x.lock"
    write_other(path, NOW)

    with pytest.raises(LockHeldError, match="already running"):
        InstanceLock(path).acquire(NOW + timedelta(seconds=30))


def test_stale_lock_can_be_taken_over(tmp_path):
    path = tmp_path / "x.lock"
    write_other(path, NOW)
    InstanceLock(path, stale_seconds=600).acquire(NOW + timedelta(hours=1))

    assert lock_holder(path, NOW + timedelta(hours=1))["pid"] == os.getpid()


def test_holder_ignores_missing_stale_or_corrupt_files(tmp_path):
    path = tmp_path / "x.lock"

    assert lock_holder(path, NOW) is None

    write_other(path, NOW)
    assert lock_holder(path, NOW + timedelta(hours=1)) is None

    path.write_text("garbage")
    assert lock_holder(path, NOW) is None


def test_release_leaves_someone_elses_lock_alone(tmp_path):
    path = tmp_path / "x.lock"
    write_other(path, NOW)
    InstanceLock(path).release()

    assert path.exists()


def test_a_crashed_runner_does_not_block_an_immediate_restart(tmp_path):
    path = tmp_path / "x.lock"
    write_other(path, NOW, pid=dead_pid())

    assert lock_holder(path, NOW + timedelta(seconds=5)) is None

    InstanceLock(path).acquire(NOW + timedelta(seconds=5))  # takes over at once

    assert lock_holder(path, NOW + timedelta(seconds=6))["pid"] == os.getpid()


def test_pid_check_can_be_turned_off(tmp_path):
    path = tmp_path / "x.lock"
    write_other(path, NOW, pid=dead_pid())

    assert lock_holder(path, NOW, check_pid=False) is not None

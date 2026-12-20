import pytest

import bot.fileutil as fileutil


def test_replace_retries_when_the_target_is_briefly_locked(tmp_path):
    source = tmp_path / "new.txt"
    target = tmp_path / "old.txt"
    source.write_text("new")
    target.write_text("old")
    real_replace, real_sleep = fileutil._replace, fileutil._sleep
    attempts = {"n": 0}

    def flaky(src, dst):
        attempts["n"] += 1

        if attempts["n"] < 3:
            raise PermissionError("file is open in another program")

        real_replace(src, dst)

    fileutil._replace = flaky
    fileutil._sleep = lambda seconds: None

    try:
        fileutil.replace_file(source, target)
    finally:
        fileutil._replace, fileutil._sleep = real_replace, real_sleep

    assert target.read_text() == "new"
    assert attempts["n"] == 3


def test_replace_gives_up_after_the_last_attempt(tmp_path):
    real_replace, real_sleep = fileutil._replace, fileutil._sleep

    def always_locked(src, dst):
        raise PermissionError("locked")

    fileutil._replace = always_locked
    fileutil._sleep = lambda seconds: None

    try:
        with pytest.raises(PermissionError):
            fileutil.replace_file(tmp_path / "a", tmp_path / "b", attempts=3)
    finally:
        fileutil._replace, fileutil._sleep = real_replace, real_sleep


def test_replace_works_normally(tmp_path):
    source = tmp_path / "a.txt"
    target = tmp_path / "b.txt"
    source.write_text("x")
    fileutil.replace_file(source, target)

    assert target.read_text() == "x" and not source.exists()

"""A heartbeat lock so only one program trades the saved account at a time.

The day-trading runner beats the lock every few seconds. The dashboard checks
it and switches to read-only while a runner is alive, so the two never
overwrite each other's changes. A crashed runner stops beating, and its lock
goes stale after a few minutes.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path

from bot.fileutil import replace_file

STALE_SECONDS = 600.0


class LockHeldError(Exception):
    """Another program is already running against this account."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _pid_alive(pid: int) -> bool:
    """True if a process with this id exists on this machine.

    On any doubt this answers True (alive), so a wrong guess can only delay a
    restart until the heartbeat goes stale; it never lets two runners overlap.
    """
    if os.name == "nt":
        return _pid_alive_windows(pid)

    try:
        os.kill(pid, 0)  # signal 0 only tests that the process exists
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # it exists but belongs to another user
    except OSError:
        return True

    return True


def _pid_alive_windows(pid: int) -> bool:
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        ERROR_ACCESS_DENIED = 5

        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)

        if not handle:
            return ctypes.get_last_error() == ERROR_ACCESS_DENIED

        try:
            code = wintypes.DWORD()

            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True

            return code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return True


def lock_holder(
    path: str | Path,
    now: datetime | None = None,
    stale_seconds: float = STALE_SECONDS,
    check_pid: bool = True,
) -> dict | None:
    """Return the live holder's details ({pid, started, beat}), or None.

    A holder whose process no longer exists (it crashed or was killed) does
    not count, so an automatic restart can take over immediately.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        beat = datetime.fromisoformat(data["beat"])
        int(data["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return None

    if beat.tzinfo is None:
        beat = beat.replace(tzinfo=timezone.utc)

    if ((now or _now()) - beat).total_seconds() > stale_seconds:
        return None

    if check_pid and not _pid_alive(int(data["pid"])):
        return None

    return data


class InstanceLock:
    def __init__(self, path: str | Path, stale_seconds: float = STALE_SECONDS):
        self.path = Path(path)
        self.stale_seconds = stale_seconds
        self.started: str | None = None

    def _write(self, now: datetime) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_name(self.path.name + f".{os.getpid()}.tmp")
        temp.write_text(
            json.dumps(
                {"pid": os.getpid(), "started": self.started, "beat": now.isoformat()}
            ),
            encoding="utf-8",
        )
        replace_file(temp, self.path)

    def acquire(self, now: datetime | None = None) -> None:
        moment = now or _now()
        holder = lock_holder(self.path, moment, self.stale_seconds)

        if holder is not None and int(holder["pid"]) != os.getpid():
            raise LockHeldError(
                f"Another auto-trader (process {holder['pid']}) is already running "
                f"on this account. Stop it first, or use a different --account file."
            )

        self.started = moment.isoformat()
        self._write(moment)

    def beat(self, now: datetime | None = None) -> None:
        self._write(now or _now())

    def release(self) -> None:
        holder = None

        try:
            holder = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return

        if holder.get("pid") == os.getpid():
            try:
                self.path.unlink()
            except OSError:
                pass

    def __enter__(self) -> "InstanceLock":
        self.acquire()
        return self

    def __exit__(self, *exc_info) -> None:
        self.release()

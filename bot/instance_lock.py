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

STALE_SECONDS = 600.0


class LockHeldError(Exception):
    """Another program is already running against this account."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def lock_holder(
    path: str | Path,
    now: datetime | None = None,
    stale_seconds: float = STALE_SECONDS,
) -> dict | None:
    """Return the live holder's details ({pid, started, beat}), or None."""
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
        os.replace(temp, self.path)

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

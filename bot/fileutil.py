"""Small file helpers that behave the same on Linux, Mac and Windows."""

from __future__ import annotations

import os
from pathlib import Path
import time

_replace = os.replace  # a separate name so tests can swap it out
_sleep = time.sleep


def replace_file(source: str | Path, target: str | Path, attempts: int = 10, delay: float = 0.05) -> None:
    """Move source over target, retrying briefly if another program has target open.

    On Windows, replacing a file fails with PermissionError while another
    program (for example the dashboard) is reading it. The read lasts a few
    milliseconds, so a short retry loop is enough. On Linux and Mac the first
    attempt always works.
    """
    for attempt in range(attempts):
        try:
            _replace(source, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise

            _sleep(delay * (attempt + 1))

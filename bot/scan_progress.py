"""Progress reporting for the whole-market scan.

Everything here is plain Python with no Streamlit imports, so it is easy to
test. The dashboard passes Streamlit's progress bar in (see
ProgressBarReporter); the scanner only ever sees a callback.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class ScanProgress:
    """A snapshot of how far a scan has got."""

    batches_done: int
    batches_total: int
    symbols_done: int  # symbols whose batch has been tried (even if it failed)
    symbols_total: int
    symbols_with_data: int = 0
    failed_batches: int = 0
    resumed: bool = False  # True when continuing a scan that was interrupted

    @property
    def fraction(self) -> float:
        """Progress from 0.0 to 1.0, by symbols."""
        if self.symbols_total <= 0:
            return 1.0

        return min(max(self.symbols_done / self.symbols_total, 0.0), 1.0)

    @property
    def finished(self) -> bool:
        return self.batches_done >= self.batches_total

    def describe(self) -> str:
        percent = int(self.fraction * 100)  # rounded down: 100% only when truly done
        text = (
            f"{self.batches_done} of {self.batches_total} batches done - "
            f"{self.symbols_done:,} of {self.symbols_total:,} symbols ({percent}%)"
        )

        if self.failed_batches:
            noun = "batch" if self.failed_batches == 1 else "batches"
            text += f" - {self.failed_batches} {noun} failed"

        if self.resumed and not self.finished:
            text += " - continuing an interrupted scan"

        return text


ProgressCallback = Callable[[ScanProgress], None]


def notify(callback: ProgressCallback | None, event: ScanProgress) -> None:
    """Send an event to a progress callback.

    A callback that raises an ordinary error is ignored: a broken progress bar
    must never stop a scan. Cancellation signals (such as Streamlit's request
    to stop a run, which are not ordinary errors) are deliberately NOT caught.
    """
    if callback is None:
        return

    try:
        callback(event)
    except Exception:
        pass


class ProgressBarReporter:
    """Shows scan progress on a progress bar.

    `create_bar` is Streamlit's st.progress (or anything shaped like it):
    create_bar(value, text=...) returns a bar with .progress(value, text=...)
    and .empty(). The bar is created on the first event, so nothing appears
    when no scan actually runs (for example when cached results are fresh).
    """

    def __init__(self, create_bar: Callable):
        self._create_bar = create_bar
        self._bar = None

    def __call__(self, progress: ScanProgress) -> None:
        text = progress.describe()

        if self._bar is None:
            self._bar = self._create_bar(progress.fraction, text=text)
        else:
            self._bar.progress(progress.fraction, text=text)

    def clear(self) -> None:
        """Remove the bar. Never raises an ordinary error."""
        bar, self._bar = self._bar, None

        if bar is None:
            return

        try:
            bar.empty()
        except Exception:
            pass

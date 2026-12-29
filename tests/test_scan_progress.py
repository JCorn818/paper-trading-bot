import pytest

from bot.scan_progress import ProgressBarReporter, ScanProgress, notify


def progress(**overrides):
    values = dict(
        batches_done=7, batches_total=25, symbols_done=1400, symbols_total=4983,
        symbols_with_data=1321, failed_batches=0, resumed=False,
    )
    values.update(overrides)
    return ScanProgress(**values)


def test_describe_shows_batches_and_symbols():
    assert progress().describe() == "7 of 25 batches done - 1,400 of 4,983 symbols (28%)"


def test_percentage_rounds_down_so_100_means_really_done():
    almost = progress(batches_done=24, symbols_done=4999, symbols_total=5000)
    done = progress(batches_done=25, symbols_done=5000, symbols_total=5000)

    assert "(99%)" in almost.describe()
    assert "(100%)" in done.describe()
    assert not almost.finished and done.finished


def test_fraction_is_clamped_and_empty_scans_count_as_complete():
    assert progress(symbols_done=0).fraction == 0.0
    assert progress(symbols_done=9_999).fraction == 1.0

    empty = ScanProgress(batches_done=0, batches_total=0, symbols_done=0, symbols_total=0)

    assert empty.fraction == 1.0
    assert empty.finished


def test_failed_batches_are_mentioned_with_correct_wording():
    assert progress(failed_batches=1).describe().endswith("- 1 batch failed")
    assert progress(failed_batches=3).describe().endswith("- 3 batches failed")


def test_resumed_note_only_while_unfinished():
    assert "continuing an interrupted scan" in progress(resumed=True).describe()

    finished = progress(resumed=True, batches_done=25, symbols_done=4983)

    assert "continuing" not in finished.describe()


def test_notify_ignores_none_and_broken_callbacks():
    event = progress()
    seen = []

    notify(None, event)
    notify(seen.append, event)

    def broken(_event):
        raise RuntimeError("progress bar exploded")

    notify(broken, event)  # must not raise

    assert seen == [event]


def test_notify_lets_cancellation_signals_through():
    class Cancel(BaseException):
        """Stands in for Streamlit's stop-the-run signal."""

    def cancel(_event):
        raise Cancel()

    with pytest.raises(Cancel):
        notify(cancel, progress())


class FakeBar:
    def __init__(self, log, value, text):
        self.log = log
        self.log.append(("create", value, text))

    def progress(self, value, text=None):
        self.log.append(("update", value, text))

    def empty(self):
        self.log.append(("empty",))


def make_reporter(log):
    return ProgressBarReporter(lambda value, text=None: FakeBar(log, value, text))


def test_reporter_creates_the_bar_lazily_then_updates_it():
    log = []
    reporter = make_reporter(log)

    assert log == []  # nothing appears until there is progress to show

    reporter(progress(symbols_done=0, batches_done=0))
    reporter(progress())

    assert [entry[0] for entry in log] == ["create", "update"]
    assert log[0][1] == 0.0
    assert log[1][2] == "7 of 25 batches done - 1,400 of 4,983 symbols (28%)"


def test_reporter_clear_removes_the_bar_and_a_new_scan_starts_a_fresh_one():
    log = []
    reporter = make_reporter(log)
    reporter(progress())
    reporter.clear()
    reporter.clear()  # clearing twice is harmless
    reporter(progress())

    assert [entry[0] for entry in log] == ["create", "empty", "create"]


def test_clearing_a_reporter_that_never_showed_anything_does_nothing():
    log = []
    make_reporter(log).clear()

    assert log == []


def test_reporter_clear_survives_a_bar_that_fails_to_close():
    class Stubborn(FakeBar):
        def empty(self):
            raise RuntimeError("cannot close")

    reporter = ProgressBarReporter(lambda value, text=None: Stubborn([], value, text))
    reporter(progress())
    reporter.clear()  # must not raise

from backtesting.results import BacktestResult


def test_backtest_result_tracks_cash():
    result = BacktestResult(
        starting_cash=1000,
        ending_cash=1200,
        trades=3,
    )

    assert result.starting_cash == 1000
    assert result.ending_cash == 1200
    assert result.trades == 3


def test_backtest_result_calculates_profit():
    result = BacktestResult(
        starting_cash=1000,
        ending_cash=1200,
        trades=3,
    )

    assert result.profit_loss == 200


def test_backtest_result_calculates_loss():
    result = BacktestResult(
        starting_cash=1000,
        ending_cash=800,
        trades=2,
    )

    assert result.profit_loss == -200


def test_backtest_result_with_no_trades():
    result = BacktestResult(
        starting_cash=1000,
        ending_cash=1000,
        trades=0,
    )

    assert result.profit_loss == 0
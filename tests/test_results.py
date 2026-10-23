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


def test_backtest_result_includes_position_values():
    result = BacktestResult(
        starting_cash=1000,
        ending_cash=800,
        trades=1,
        starting_positions_value=200,
        ending_positions_value=400,
    )

    assert result.starting_value == 1200
    assert result.ending_value == 1200
    assert result.profit_loss == 0


def test_backtest_result_tracks_position_gain():
    result = BacktestResult(
        starting_cash=1000,
        ending_cash=900,
        trades=1,
        starting_positions_value=0,
        ending_positions_value=150,
    )

    assert result.starting_value == 1000
    assert result.ending_value == 1050
    assert result.profit_loss == 50
from bot.strategy import generate_signal
from backtesting.backtester import Backtester


def test_backtester_generates_signals():
    backtester = Backtester(generate_signal)

    prices = [90, 100, 110]

    signals = backtester.run(prices, 100)

    assert signals == ["SELL", "HOLD", "BUY"]


def test_backtester_with_all_buy_signals():
    backtester = Backtester(generate_signal)

    prices = [110, 120, 130]

    signals = backtester.run(prices, 100)

    assert signals == ["BUY", "BUY", "BUY"]


def test_backtester_with_all_sell_signals():
    backtester = Backtester(generate_signal)

    prices = [70, 80, 90]

    signals = backtester.run(prices, 100)

    assert signals == ["SELL", "SELL", "SELL"]


def test_backtester_with_empty_prices():
    backtester = Backtester(generate_signal)

    signals = backtester.run([], 100)

    assert signals == []
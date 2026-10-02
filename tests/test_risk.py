from bot.risk import RiskManager


def test_buy_within_limit():
    risk = RiskManager(max_trade_value=1000)

    assert risk.approve_buy(5, 100) is True


def test_buy_over_limit():
    risk = RiskManager(max_trade_value=1000)

    assert risk.approve_buy(20, 100) is False


def test_buy_invalid_shares():
    risk = RiskManager(max_trade_value=1000)

    assert risk.approve_buy(0, 100) is False


def test_buy_invalid_price():
    risk = RiskManager(max_trade_value=1000)

    assert risk.approve_buy(5, 0) is False


def test_sell_valid():
    risk = RiskManager(max_trade_value=1000)

    assert risk.approve_sell(5, 100) is True


def test_sell_invalid_shares():
    risk = RiskManager(max_trade_value=1000)

    assert risk.approve_sell(0, 100) is False
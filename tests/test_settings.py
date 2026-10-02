from config.settings import STARTING_CASH, MAX_TRADE_VALUE, DEFAULT_SYMBOL


def test_starting_cash():
    assert STARTING_CASH == 10000.0


def test_max_trade_value():
    assert MAX_TRADE_VALUE == 1000.0


def test_default_symbol():
    assert DEFAULT_SYMBOL == "AAPL"
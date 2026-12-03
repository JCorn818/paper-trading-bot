import pytest

from bot.execution_costs import CostModel


def test_buy_fills_higher_and_sell_fills_lower():
    costs = CostModel(slippage_bps=10)  # 0.10%

    assert costs.fill_price("BUY", 100.0) == pytest.approx(100.10)
    assert costs.fill_price("SELL", 100.0) == pytest.approx(99.90)


def test_zero_slippage_fills_at_price():
    costs = CostModel(slippage_bps=0)

    assert costs.fill_price("buy", 50.0) == 50.0


def test_commission_combines_per_trade_and_per_share():
    costs = CostModel(commission_per_trade=1.0, commission_per_share=0.01)

    assert costs.commission(100) == pytest.approx(2.0)


def test_invalid_values_are_rejected():
    with pytest.raises(ValueError):
        CostModel(slippage_bps=-1)

    with pytest.raises(ValueError):
        CostModel(slippage_bps=10_000)

    with pytest.raises(ValueError):
        CostModel(commission_per_trade=float("nan"))

    with pytest.raises(ValueError, match="BUY or SELL"):
        CostModel().fill_price("HOLD", 10.0)

    with pytest.raises(ValueError, match="Price"):
        CostModel().fill_price("BUY", 0)

    with pytest.raises(ValueError, match="Shares"):
        CostModel().commission(0)


def test_round_trip_through_dict():
    costs = CostModel(1.0, 0.005, 7.5)

    assert CostModel.from_dict(costs.to_dict()) == costs


def test_per_order_slippage_overrides_the_default():
    costs = CostModel(slippage_bps=5)

    assert costs.fill_price("BUY", 100.0, slippage_bps=100) == pytest.approx(101.0)
    assert costs.fill_price("SELL", 100.0, slippage_bps=100) == pytest.approx(99.0)
    assert costs.fill_price("BUY", 100.0) == pytest.approx(100.05)

    with pytest.raises(ValueError):
        costs.fill_price("BUY", 100.0, slippage_bps=-1)

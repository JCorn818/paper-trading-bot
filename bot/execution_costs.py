"""Trading costs for the paper account: commissions and slippage.

Slippage models the fact that a real order rarely fills exactly at the last
price: buys fill a little higher and sells a little lower.
"""

from dataclasses import asdict, dataclass
import math


def _check_non_negative(name: str, value: float) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError(f"{name} must be a non-negative number")


@dataclass(frozen=True)
class CostModel:
    """Commission and slippage settings.

    slippage_bps is in basis points: 5 means 0.05% (1 bp = 0.01%).
    """

    commission_per_trade: float = 0.0
    commission_per_share: float = 0.0
    slippage_bps: float = 5.0

    def __post_init__(self) -> None:
        _check_non_negative("commission_per_trade", self.commission_per_trade)
        _check_non_negative("commission_per_share", self.commission_per_share)
        _check_non_negative("slippage_bps", self.slippage_bps)

        if self.slippage_bps >= 10_000:
            raise ValueError("slippage_bps must be below 10,000")

    def fill_price(
        self,
        side: str,
        price: float,
        slippage_bps: float | None = None,
    ) -> float:
        """Return the simulated fill price for a BUY or SELL.

        slippage_bps overrides the model's default for this one order, which
        lets thinly traded stocks be charged more than liquid ones.
        """
        if slippage_bps is not None:
            _check_non_negative("slippage_bps", slippage_bps)

            if slippage_bps >= 10_000:
                raise ValueError("slippage_bps must be below 10,000")

        cleaned_side = side.strip().upper()

        if cleaned_side not in {"BUY", "SELL"}:
            raise ValueError("Side must be BUY or SELL")

        if (
            isinstance(price, bool)
            or not isinstance(price, (int, float))
            or not math.isfinite(price)
            or price <= 0
        ):
            raise ValueError("Price must be a positive finite number")

        applied_bps = self.slippage_bps if slippage_bps is None else slippage_bps
        slippage = price * applied_bps / 10_000

        if cleaned_side == "BUY":
            return round(price + slippage, 6)

        return round(price - slippage, 6)

    def commission(self, shares: int) -> float:
        """Return the commission charged for one order."""
        if isinstance(shares, bool) or not isinstance(shares, int) or shares <= 0:
            raise ValueError("Shares must be a positive integer")

        return round(
            self.commission_per_trade + self.commission_per_share * shares,
            6,
        )

    def to_dict(self) -> dict[str, float]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "CostModel":
        return cls(
            commission_per_trade=data.get("commission_per_trade", 0.0),
            commission_per_share=data.get("commission_per_share", 0.0),
            slippage_bps=data.get("slippage_bps", 5.0),
        )

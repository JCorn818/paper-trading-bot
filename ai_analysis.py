"""Optional AI second opinion for proposed paper buys.

How it is used: before the auto-trader buys, Claude can review a numeric
snapshot of the stock. The AI can only BLOCK a buy (if it is clearly
bearish). It can never start a trade, size a trade, or sell.

Needs the ANTHROPIC_API_KEY environment variable and the `anthropic`
package. API usage is billed separately from a claude.ai subscription.
Never put the key in the repo.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
import json
import math
import os
import statistics

DEFAULT_MODEL = "claude-haiku-5-5"
STANCES = {"BULLISH", "BEARISH", "NEUTRAL"}

SYSTEM_PROMPT = (
    "You are a cautious equity research assistant reviewing a proposed "
    "PAPER (simulated) trade. You only receive numeric technical data about "
    "price and volume. You cannot see news, earnings, or fundamentals, so do "
    "not claim to know them. Respond with ONLY a JSON object, no other text, "
    'in this shape: {"stance": "BULLISH" | "BEARISH" | "NEUTRAL", '
    '"confidence": <number from 0 to 1>, "summary": "<at most 2 sentences>", '
    '"risks": ["<at most 3 short strings>"]}. '
    "Do not suggest position sizes or prices."
)


@dataclass(frozen=True)
class AIVerdict:
    stance: str
    confidence: float
    summary: str
    risks: list[str] = field(default_factory=list)
    error: str | None = None


def _rsi(closes: Sequence[float], period: int = 14) -> float | None:
    """Wilder's relative strength index."""
    if len(closes) < period + 1:
        return None

    deltas = [b - a for a, b in zip(closes[:-1], closes[1:])]
    gains = [max(d, 0.0) for d in deltas]
    losses = [max(-d, 0.0) for d in deltas]

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for gain, loss in zip(gains[period:], losses[period:]):
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period

    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0

    return 100 - 100 / (1 + avg_gain / avg_loss)


def _round(value: float | None, digits: int = 2) -> float | None:
    if value is None or not math.isfinite(value):
        return None

    return round(value, digits)


def build_snapshot(symbol: str, candles: Sequence) -> dict:
    """Summarize completed candles into a few simple indicators."""
    closes = [float(c.close) for c in candles]
    volumes = [c.volume for c in candles if getattr(c, "volume", None) is not None]

    if len(closes) < 2:
        raise ValueError("Need at least 2 candles to build a snapshot")

    returns = [b / a - 1 for a, b in zip(closes[:-1], closes[1:])]
    recent_returns = returns[-20:]

    sma20 = sum(closes[-20:]) / len(closes[-20:]) if len(closes) >= 20 else None
    sma50 = sum(closes[-50:]) / len(closes[-50:]) if len(closes) >= 50 else None

    momentum = None

    if len(closes) > 20:
        momentum = (closes[-1] / closes[-21] - 1) * 100

    volume_ratio = None

    if len(volumes) >= 21 and sum(volumes[-21:-1]) > 0:
        volume_ratio = volumes[-1] / (sum(volumes[-21:-1]) / 20)

    volatility = (
        statistics.pstdev(recent_returns) * 100
        if len(recent_returns) >= 2
        else None
    )

    recent_high = max(closes[-20:])

    return {
        "symbol": symbol.strip().upper(),
        "candles_available": len(closes),
        "last_close": _round(closes[-1]),
        "sma_20": _round(sma20),
        "sma_50": _round(sma50),
        "rsi_14": _round(_rsi(closes)),
        "momentum_20_candles_pct": _round(momentum),
        "volatility_20_candles_pct": _round(volatility),
        "volume_vs_20_candle_average": _round(volume_ratio),
        "pct_below_20_candle_high": _round((1 - closes[-1] / recent_high) * 100),
    }


def build_prompt(snapshot: dict, signal: str, reason: str) -> str:
    return (
        "A rules-based strategy wants to BUY this stock in a paper account.\n"
        f"Strategy signal: {signal} ({reason})\n"
        "Technical snapshot (JSON):\n"
        f"{json.dumps(snapshot, indent=2)}\n"
        "Does the data support or argue against this buy?"
    )


def parse_verdict(text: str) -> AIVerdict:
    """Turn the model's reply into an AIVerdict; bad replies become errors."""
    start = text.find("{")
    end = text.rfind("}")

    if start == -1 or end <= start:
        return AIVerdict("NEUTRAL", 0.0, "", error="Reply contained no JSON object")

    try:
        data = json.loads(text[start:end + 1])
        stance = str(data["stance"]).strip().upper()
        confidence = float(data["confidence"])
    except (ValueError, KeyError, TypeError):
        return AIVerdict("NEUTRAL", 0.0, "", error="Reply was not valid verdict JSON")

    if stance not in STANCES or not math.isfinite(confidence):
        return AIVerdict("NEUTRAL", 0.0, "", error="Reply had an invalid stance or confidence")

    risks = data.get("risks", [])

    if not isinstance(risks, list):
        risks = []

    return AIVerdict(
        stance=stance,
        confidence=min(max(confidence, 0.0), 1.0),
        summary=str(data.get("summary", ""))[:400],
        risks=[str(item)[:200] for item in risks[:3]],
    )


class ClaudeAnalyst:
    """Asks Claude for a verdict. Pass `client` to use a fake in tests."""

    def __init__(self, client=None, model: str | None = None, max_tokens: int = 600):
        self._client = client
        self.model = model or os.environ.get("ANTHROPIC_MODEL") or DEFAULT_MODEL
        self.max_tokens = max_tokens

    def _get_client(self):
        if self._client is None:
            if not os.environ.get("ANTHROPIC_API_KEY"):
                raise RuntimeError("ANTHROPIC_API_KEY is not set")

            import anthropic  # imported here so the package is optional

            self._client = anthropic.Anthropic()

        return self._client

    def analyze(self, snapshot: dict, signal: str, reason: str) -> AIVerdict:
        try:
            response = self._get_client().messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=SYSTEM_PROMPT,
                messages=[
                    {"role": "user", "content": build_prompt(snapshot, signal, reason)}
                ],
            )
            text = "".join(
                block.text
                for block in response.content
                if getattr(block, "type", None) == "text"
            )
        except Exception as exc:  # network, auth, missing package, etc.
            return AIVerdict(
                "NEUTRAL", 0.0, "", error=f"{type(exc).__name__}: {exc}"
            )

        return parse_verdict(text)


def review_buy(
    verdict: AIVerdict,
    min_confidence: float = 0.6,
    fail_open: bool = False,
) -> tuple[bool, str]:
    """Decide whether the AI lets a buy go ahead. It can only block."""
    if verdict.error:
        if fail_open:
            return True, f"AI unavailable ({verdict.error}); allowed"

        return False, f"AI unavailable ({verdict.error}); buy held back"

    if verdict.stance == "BEARISH" and verdict.confidence >= min_confidence:
        return False, (
            f"AI vetoed: bearish ({verdict.confidence:.0%}) - {verdict.summary}"
        )

    return True, f"AI {verdict.stance.lower()} ({verdict.confidence:.0%})"

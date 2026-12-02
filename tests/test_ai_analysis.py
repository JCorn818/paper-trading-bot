from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from bot.ai_analysis import (
    AIVerdict,
    ClaudeAnalyst,
    build_prompt,
    build_snapshot,
    parse_verdict,
    review_buy,
)
from bot.intraday_data import IntradayCandle

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def candles(closes, volume=1000):
    return [
        IntradayCandle(START + timedelta(days=i), c, c + 1, c - 1, c, volume)
        for i, c in enumerate(closes)
    ]


class FakeClient:
    def __init__(self, text=None, error=None):
        self.text, self.error, self.calls = text, error, []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)

        if self.error:
            raise self.error

        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self.text)])


def test_snapshot_values():
    closes = [100.0 + i for i in range(60)]
    snap = build_snapshot("aapl", candles(closes))

    assert snap["symbol"] == "AAPL"
    assert snap["last_close"] == 159.0
    assert snap["sma_20"] == pytest.approx(149.5)
    assert snap["sma_50"] == pytest.approx(134.5)
    assert snap["rsi_14"] == 100.0  # only ever up
    assert snap["momentum_20_candles_pct"] == pytest.approx((159 / 139 - 1) * 100, abs=0.01)
    assert snap["volume_vs_20_candle_average"] == 1.0


def test_snapshot_with_little_data_uses_none_and_needs_two_candles():
    snap = build_snapshot("X", candles([10.0, 11.0, 12.0]))

    assert snap["sma_20"] is None
    assert snap["rsi_14"] is None
    assert snap["momentum_20_candles_pct"] is None

    with pytest.raises(ValueError):
        build_snapshot("X", candles([10.0]))


def test_parse_verdict_accepts_json_with_extra_text():
    text = 'Sure! {"stance": "bearish", "confidence": 1.7, "summary": "Weak", "risks": ["a","b","c","d"]}'
    verdict = parse_verdict(text)

    assert verdict.stance == "BEARISH"
    assert verdict.confidence == 1.0  # clamped
    assert verdict.risks == ["a", "b", "c"]
    assert verdict.error is None


def test_parse_verdict_rejects_garbage():
    for text in ("no json here", "{bad json}", '{"stance": "MAYBE", "confidence": 0.5}', '{"stance": "BULLISH"}'):
        assert parse_verdict(text).error is not None


def test_analyst_returns_parsed_verdict_and_sends_expected_request():
    client = FakeClient('{"stance": "BULLISH", "confidence": 0.8, "summary": "ok", "risks": []}')
    analyst = ClaudeAnalyst(client=client, model="test-model")
    verdict = analyst.analyze({"symbol": "AAPL"}, "BUY", "crossover")

    assert verdict.stance == "BULLISH"
    call = client.calls[0]
    assert call["model"] == "test-model"
    assert "AAPL" in call["messages"][0]["content"]
    assert "JSON" in call["system"]


def test_analyst_turns_failures_into_error_verdicts():
    analyst = ClaudeAnalyst(client=FakeClient(error=RuntimeError("boom")))
    verdict = analyst.analyze({}, "BUY", "x")

    assert verdict.error and "boom" in verdict.error


def test_missing_api_key_is_an_error_verdict_not_a_crash(tmp_path):
    import os

    saved = os.environ.pop("ANTHROPIC_API_KEY", None)

    try:
        verdict = ClaudeAnalyst().analyze({}, "BUY", "x")
    finally:
        if saved is not None:
            os.environ["ANTHROPIC_API_KEY"] = saved

    assert verdict.error and "ANTHROPIC_API_KEY" in verdict.error


def test_review_buy_can_only_block_confident_bearish_views():
    bearish_sure = AIVerdict("BEARISH", 0.9, "weak")
    bearish_unsure = AIVerdict("BEARISH", 0.3, "meh")
    bullish = AIVerdict("BULLISH", 0.9, "strong")
    neutral = AIVerdict("NEUTRAL", 0.5, "")

    assert review_buy(bearish_sure)[0] is False
    assert review_buy(bearish_unsure)[0] is True
    assert review_buy(bullish)[0] is True
    assert review_buy(neutral)[0] is True


def test_review_buy_when_ai_is_down():
    down = AIVerdict("NEUTRAL", 0.0, "", error="timeout")

    assert review_buy(down)[0] is False  # fails closed by default
    assert review_buy(down, fail_open=True)[0] is True


def test_prompt_contains_signal_and_data():
    prompt = build_prompt({"symbol": "AAPL"}, "BUY", "crossover")

    assert "BUY" in prompt and "crossover" in prompt and "AAPL" in prompt

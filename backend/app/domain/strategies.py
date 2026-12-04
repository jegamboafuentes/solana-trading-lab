"""Rules that turn one completed candle into BUY, SELL, HOLD, or NO_TRADE.

HOLD means the strategy looked and has nothing to do. NO_TRADE means it
cannot decide because an input is missing. Neither one is an order.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.domain.indicators import IndicatorReading
from app.exchange.types import Candle

BUY = "BUY"
SELL = "SELL"
HOLD = "HOLD"
NO_TRADE = "NO_TRADE"


@dataclass(frozen=True)
class StrategyDecision:
    strategy_key: str
    action: str
    reason: str


def decide_momentum(reading: IndicatorReading | None) -> StrategyDecision:
    key = "momentum"
    if reading is None or None in {reading.ema_9, reading.ema_21, reading.roc, reading.rsi_14}:
        return StrategyDecision(key, NO_TRADE, "Momentum indicators are not ready.")
    assert reading.ema_9 is not None and reading.ema_21 is not None
    assert reading.roc is not None and reading.rsi_14 is not None
    rising = reading.ema_9 > reading.ema_21 and reading.roc > 0 and Decimal("55") <= reading.rsi_14 <= Decimal("70")
    if rising:
        return StrategyDecision(key, BUY, "Short EMA is above the longer EMA and momentum is positive.")
    falling = reading.ema_9 < reading.ema_21 and reading.roc < 0
    if falling:
        return StrategyDecision(key, SELL, "Short EMA is below the longer EMA and momentum is negative.")
    return StrategyDecision(key, HOLD, "Momentum has no entry or exit.")


def decide_mean_reversion(reading: IndicatorReading | None) -> StrategyDecision:
    key = "mean_reversion"
    if reading is None or None in {reading.bb_lower, reading.bb_middle, reading.rsi_14}:
        return StrategyDecision(key, NO_TRADE, "Mean-reversion indicators are not ready.")
    assert reading.bb_lower is not None and reading.bb_middle is not None and reading.rsi_14 is not None
    washed_out = reading.close < reading.bb_lower and reading.rsi_14 < Decimal("30")
    if washed_out:
        return StrategyDecision(key, BUY, "Price is below the lower band and RSI is washed out.")
    reverted = reading.close > reading.bb_middle and reading.rsi_14 > Decimal("55")
    if reverted:
        return StrategyDecision(key, SELL, "Price has reverted through the middle band.")
    return StrategyDecision(key, HOLD, "Mean reversion has no entry or exit.")


def decide_breakout(candles: list[Candle], reading: IndicatorReading | None) -> StrategyDecision:
    key = "breakout"
    if reading is None or reading.relative_volume is None or len(candles) < 21:
        return StrategyDecision(key, NO_TRADE, "Breakout needs a prior 20-candle range.")
    prior = candles[-21:-1]
    prior_high = max(candle.high for candle in prior)
    prior_low = min(candle.low for candle in prior)
    if reading.close > prior_high and reading.relative_volume >= Decimal("1.5"):
        return StrategyDecision(key, BUY, "Close broke the prior 20-candle high on high volume.")
    if reading.close < prior_low:
        return StrategyDecision(key, SELL, "Close lost the prior 20-candle low.")
    return StrategyDecision(key, HOLD, "Breakout has no entry or exit.")


def decide(strategy_key: str, candles: list[Candle], reading: IndicatorReading | None) -> StrategyDecision:
    if strategy_key == "momentum":
        return decide_momentum(reading)
    if strategy_key == "mean_reversion":
        return decide_mean_reversion(reading)
    if strategy_key == "breakout":
        return decide_breakout(candles, reading)
    return StrategyDecision(strategy_key, NO_TRADE, "This strategy does not trade in the paper cycle.")

"""Indicators computed only from candles at or before the requested index.

A value at index i is a function of candles[: i + 1]. Extending the series
cannot change an earlier index. Callers must pass completed candles only.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.exchange.types import Candle

_ZERO = Decimal("0")
_ONE = Decimal("1")
_HUNDRED = Decimal("100")


@dataclass(frozen=True)
class IndicatorReading:
    close: Decimal
    rsi_14: Decimal | None
    ema_9: Decimal | None
    ema_21: Decimal | None
    ema_50: Decimal | None
    ema_200: Decimal | None
    macd: Decimal | None
    macd_signal: Decimal | None
    macd_hist: Decimal | None
    bb_upper: Decimal | None
    bb_middle: Decimal | None
    bb_lower: Decimal | None
    atr_14: Decimal | None
    relative_volume: Decimal | None
    roc: Decimal | None
    support: Decimal | None
    resistance: Decimal | None


def indicators_at(candles: tuple[Candle, ...] | list[Candle], index: int) -> IndicatorReading | None:
    if index < 0 or index >= len(candles):
        return None
    window = list(candles[: index + 1])
    closes = [candle.close for candle in window]
    highs = [candle.high for candle in window]
    lows = [candle.low for candle in window]
    volumes = [candle.volume for candle in window]
    ema9 = _ema(closes, 9)
    ema21 = _ema(closes, 21)
    ema50 = _ema(closes, 50)
    ema200 = _ema(closes, 200)
    macd, macd_signal, macd_hist = _macd(closes)
    middle, upper, lower = _bollinger(closes, 20, Decimal("2"))
    return IndicatorReading(
        close=closes[-1],
        rsi_14=_rsi(closes, 14),
        ema_9=ema9,
        ema_21=ema21,
        ema_50=ema50,
        ema_200=ema200,
        macd=macd,
        macd_signal=macd_signal,
        macd_hist=macd_hist,
        bb_upper=upper,
        bb_middle=middle,
        bb_lower=lower,
        atr_14=_atr(highs, lows, closes, 14),
        relative_volume=_relative_volume(volumes, 20),
        roc=_roc(closes, 12),
        support=min(lows[-20:]) if lows else None,
        resistance=max(highs[-20:]) if highs else None,
    )


def _ema(values: list[Decimal], period: int) -> Decimal | None:
    series = _ema_series(values, period)
    return series[-1] if series else None


def _ema_series(values: list[Decimal], period: int) -> list[Decimal | None]:
    if len(values) < period:
        return [None] * len(values)
    seed = sum(values[:period], _ZERO) / Decimal(period)
    output: list[Decimal | None] = [None] * (period - 1) + [seed]
    weight = Decimal(2) / Decimal(period + 1)
    previous = seed
    for value in values[period:]:
        previous = value * weight + previous * (_ONE - weight)
        output.append(previous)
    return output


def _rsi(closes: list[Decimal], period: int) -> Decimal | None:
    if len(closes) <= period:
        return None
    gains: list[Decimal] = []
    losses: list[Decimal] = []
    for index in range(1, period + 1):
        delta = closes[index] - closes[index - 1]
        gains.append(delta if delta > 0 else _ZERO)
        losses.append(-delta if delta < 0 else _ZERO)
    average_gain = sum(gains, _ZERO) / Decimal(period)
    average_loss = sum(losses, _ZERO) / Decimal(period)
    for index in range(period + 1, len(closes)):
        delta = closes[index] - closes[index - 1]
        gain = delta if delta > 0 else _ZERO
        loss = -delta if delta < 0 else _ZERO
        average_gain = (average_gain * Decimal(period - 1) + gain) / Decimal(period)
        average_loss = (average_loss * Decimal(period - 1) + loss) / Decimal(period)
    return _rsi_value(average_gain, average_loss)


def _rsi_value(average_gain: Decimal, average_loss: Decimal) -> Decimal:
    if average_loss == 0:
        return _HUNDRED if average_gain > 0 else Decimal("50")
    relative = average_gain / average_loss
    return _HUNDRED - (_HUNDRED / (_ONE + relative))


def _macd(closes: list[Decimal]) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    fast = _ema_series(closes, 12)
    slow = _ema_series(closes, 26)
    line: list[Decimal] = []
    for fast_value, slow_value in zip(fast, slow, strict=True):
        if fast_value is None or slow_value is None:
            continue
        line.append(fast_value - slow_value)
    if not line:
        return None, None, None
    signal = _ema(line, 9)
    macd = line[-1]
    if signal is None:
        return macd, None, None
    return macd, signal, macd - signal


def _bollinger(closes: list[Decimal], period: int, width: Decimal) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    if len(closes) < period:
        return None, None, None
    sample = closes[-period:]
    middle = sum(sample, _ZERO) / Decimal(period)
    variance = sum((value - middle) ** 2 for value in sample) / Decimal(period)
    deviation = variance.sqrt()
    return middle, middle + width * deviation, middle - width * deviation


def _atr(highs: list[Decimal], lows: list[Decimal], closes: list[Decimal], period: int) -> Decimal | None:
    if len(closes) < period:
        return None
    true_ranges = [highs[0] - lows[0]]
    for index in range(1, len(closes)):
        true_ranges.append(
            max(
                highs[index] - lows[index],
                abs(highs[index] - closes[index - 1]),
                abs(lows[index] - closes[index - 1]),
            )
        )
    previous = sum(true_ranges[:period], _ZERO) / Decimal(period)
    for true_range in true_ranges[period:]:
        previous = (previous * Decimal(period - 1) + true_range) / Decimal(period)
    return previous


def _relative_volume(volumes: list[Decimal], period: int) -> Decimal | None:
    if len(volumes) <= period:
        return None
    baseline = volumes[-(period + 1) : -1]
    average = sum(baseline, _ZERO) / Decimal(period)
    if average == 0:
        return None
    return volumes[-1] / average


def _roc(closes: list[Decimal], period: int) -> Decimal | None:
    if len(closes) <= period or closes[-1 - period] == 0:
        return None
    base = closes[-1 - period]
    return (closes[-1] - base) / base * _HUNDRED

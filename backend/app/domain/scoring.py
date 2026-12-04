"""Opportunity score. Weights are passed in so the formula does not own them."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from app.domain.constants import (
    GRANULARITY_SECONDS,
    MAX_SPREAD_BPS,
    MIN_VOLUME_24H,
    SCORE_BUCKETS,
    SCORE_WEIGHTS,
    SNAPSHOT_MAX_AGE_SECONDS,
)
from app.domain.indicators import IndicatorReading

_ZERO = Decimal("0")
_HUNDRED = Decimal("100")


@dataclass(frozen=True)
class ScoreAssessment:
    score: Decimal | None
    bucket: str | None
    status: str
    components: dict[str, Decimal]


def score_bucket(score: Decimal) -> str:
    label = SCORE_BUCKETS[0][1]
    for lower, name in SCORE_BUCKETS:
        if score >= lower:
            label = name
    return label


def candle_is_fresh(open_time: datetime, granularity: str, now: datetime) -> bool:
    duration = timedelta(seconds=GRANULARITY_SECONDS[granularity])
    closed_at = open_time + duration
    return timedelta(0) <= now - closed_at <= duration * 2


def snapshot_is_fresh(observed_at: datetime, now: datetime) -> bool:
    age = now - observed_at
    return timedelta(0) <= age <= timedelta(seconds=SNAPSHOT_MAX_AGE_SECONDS)


def assess_opportunity(
    reading: IndicatorReading | None,
    *,
    eligible: bool,
    spread_bps: Decimal | None,
    volume_24h: Decimal | None,
    snapshot_at: datetime | None,
    candle_open: datetime | None,
    granularity: str,
    now: datetime,
    weights: dict[str, Decimal] | None = None,
) -> ScoreAssessment:
    """Return a score only when the book is eligible, fresh, and liquid enough."""

    if not eligible:
        return ScoreAssessment(None, None, "ineligible", {})
    if reading is None or snapshot_at is None or candle_open is None:
        return ScoreAssessment(None, None, "not_scored", {})
    if not snapshot_is_fresh(snapshot_at, now) or not candle_is_fresh(candle_open, granularity, now):
        return ScoreAssessment(None, None, "stale", {})
    if spread_bps is None or spread_bps > MAX_SPREAD_BPS:
        return ScoreAssessment(None, None, "wide_spread", {})
    if volume_24h is None or volume_24h < MIN_VOLUME_24H:
        return ScoreAssessment(None, None, "thin_volume", {})

    chosen = weights or SCORE_WEIGHTS
    components = {
        "momentum": _momentum(reading.roc),
        "volume": _volume(reading.relative_volume),
        "indicators": _rsi_component(reading.rsi_14),
        "trend": _trend(reading),
        "liquidity": _liquidity(spread_bps, volume_24h),
        "risk_adjusted": _risk(reading),
    }
    if any(value is None for value in components.values()):
        present = {key: value for key, value in components.items() if value is not None}
        return ScoreAssessment(None, None, "insufficient_history", present)

    weight_total = sum(chosen.values(), _ZERO)
    if weight_total <= 0:
        return ScoreAssessment(None, None, "not_scored", {})
    weighted = sum((components[key] * chosen[key] for key in chosen), _ZERO) / weight_total
    score = _clamp(weighted, _ZERO, _HUNDRED)
    return ScoreAssessment(score, score_bucket(score), "scored", {key: value for key, value in components.items() if value is not None})


def _momentum(roc: Decimal | None) -> Decimal | None:
    if roc is None:
        return None
    clamped = _clamp(roc, Decimal("-8"), Decimal("8"))
    return (clamped + Decimal("8")) / Decimal("16") * _HUNDRED


def _volume(relative_volume: Decimal | None) -> Decimal | None:
    if relative_volume is None:
        return None
    if relative_volume >= 3:
        return _HUNDRED
    if relative_volume >= 1:
        return Decimal("40") + (relative_volume - 1) * Decimal("30")
    return _clamp(relative_volume * Decimal("40"), _ZERO, Decimal("40"))


def _rsi_component(rsi: Decimal | None) -> Decimal | None:
    if rsi is None:
        return None
    return _clamp(_HUNDRED - abs(rsi - Decimal("60")) * Decimal("2.2"), _ZERO, _HUNDRED)


def _trend(reading: IndicatorReading) -> Decimal | None:
    if reading.ema_21 is None:
        return None
    if reading.ema_50 is not None and reading.close > reading.ema_21 > reading.ema_50:
        score = Decimal("85")
    elif reading.close > reading.ema_21:
        score = Decimal("60")
    elif reading.ema_50 is not None and reading.close > reading.ema_50:
        score = Decimal("45")
    else:
        score = Decimal("20")
    if reading.ema_200 is not None:
        score = score + Decimal("10") if reading.close > reading.ema_200 else score - Decimal("10")
    return _clamp(score, _ZERO, _HUNDRED)


def _liquidity(spread_bps: Decimal, volume_24h: Decimal) -> Decimal:
    spread_score = _clamp(_HUNDRED - spread_bps * Decimal("2"), _ZERO, _HUNDRED)
    if volume_24h >= Decimal("2000000"):
        volume_score = _HUNDRED
    elif volume_24h >= Decimal("100000"):
        volume_score = Decimal("40") + (volume_24h - Decimal("100000")) / Decimal("1900000") * Decimal("60")
    else:
        volume_score = volume_24h / Decimal("100000") * Decimal("40")
    return (spread_score + volume_score) / Decimal("2")


def _risk(reading: IndicatorReading) -> Decimal | None:
    if reading.atr_14 is None or reading.close == 0:
        return None
    atr_percent = reading.atr_14 / reading.close * _HUNDRED
    if atr_percent <= 1:
        return Decimal("90")
    if atr_percent <= 3:
        return Decimal("70")
    if atr_percent <= 6:
        return Decimal("40")
    return Decimal("15")


def _clamp(value: Decimal, low: Decimal, high: Decimal) -> Decimal:
    return min(high, max(low, value))

"""Drop the candle bucket that has not closed yet."""

from datetime import datetime, timedelta

from app.domain.constants import GRANULARITY_SECONDS
from app.exchange.types import Candle


def completed_candles(candles: tuple[Candle, ...] | list[Candle], granularity: str, now: datetime) -> tuple[Candle, ...]:
    seconds = GRANULARITY_SECONDS[granularity]
    duration = timedelta(seconds=seconds)
    closed = [candle for candle in candles if candle.start + duration <= now]
    return tuple(sorted(closed, key=lambda candle: candle.start))

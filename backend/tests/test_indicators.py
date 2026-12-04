"""Indicator math, look-ahead exclusion, freshness, and candle pagination."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.domain.constants import CANDLE_LIMIT_MAX
from app.domain.indicators import indicators_at
from app.domain.scoring import assess_opportunity, candle_is_fresh, score_bucket
from app.exchange.mock import MockExchange
from app.exchange.types import Candle
from app.models import Base, OhlcvCandle
from app.services.market import sync_candle_history


def _candles(closes: list[str], start: datetime | None = None) -> list[Candle]:
    opened = start or datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = []
    for index, close_text in enumerate(closes):
        close = Decimal(close_text)
        rows.append(
            Candle(
                start=opened + timedelta(hours=index),
                open=close,
                high=close + Decimal("1"),
                low=close - Decimal("1"),
                close=close,
                volume=Decimal("1000") + Decimal(index),
            )
        )
    return rows


def test_rising_series_rsi_is_one_hundred_and_falling_series_is_zero():
    rising = indicators_at(_candles([str(10 + index) for index in range(20)]), 19)
    falling = indicators_at(_candles([str(40 - index) for index in range(20)]), 19)
    assert rising is not None and rising.rsi_14 == Decimal("100")
    assert falling is not None and falling.rsi_14 == Decimal("0")


def test_ema_seed_is_the_simple_average_then_weights_the_next_close():
    reading = indicators_at(_candles(["1", "2", "3", "4", "5", "6", "7", "8", "9"]), 8)
    assert reading is not None
    assert reading.ema_9 == Decimal("5")
    later = indicators_at(_candles(["1", "2", "3", "4", "5", "6", "7", "8", "9", "11"]), 9)
    assert later is not None and later.ema_9 == Decimal("6.2")


def test_indicators_ignore_candles_after_the_requested_index():
    series = _candles([str(20 + (index % 4)) for index in range(40)])
    at_thirty = indicators_at(series, 30)
    with_future = indicators_at(series[:31] + _candles(["500"], series[30].start + timedelta(hours=1)), 30)
    assert at_thirty == with_future
    assert at_thirty is not None
    assert at_thirty.rsi_14 is not None
    assert at_thirty.ema_21 is not None
    assert at_thirty.support is not None
    assert at_thirty.resistance is not None


def test_score_buckets_and_stale_or_thin_books_are_rejected():
    assert score_bucket(Decimal("0")) == "Avoid"
    assert score_bucket(Decimal("20")) == "Monitor"
    assert score_bucket(Decimal("40")) == "Potential"
    assert score_bucket(Decimal("60")) == "Strong"
    assert score_bucket(Decimal("80")) == "Very strong"
    series = _candles([str(50 + (index % 3) * Decimal("0.1")) for index in range(220)])
    reading = indicators_at(series, 219)
    now = series[-1].start + timedelta(hours=1, minutes=5)
    scored = assess_opportunity(
        reading,
        eligible=True,
        spread_bps=Decimal("5"),
        volume_24h=Decimal("500000"),
        snapshot_at=now - timedelta(minutes=1),
        candle_open=series[-1].start,
        granularity="ONE_HOUR",
        now=now,
    )
    assert scored.status == "scored"
    assert scored.score is not None and Decimal("0") <= scored.score <= Decimal("100")
    assert scored.bucket == score_bucket(scored.score)

    stale = assess_opportunity(
        reading,
        eligible=True,
        spread_bps=Decimal("5"),
        volume_24h=Decimal("500000"),
        snapshot_at=now - timedelta(hours=2),
        candle_open=series[-1].start,
        granularity="ONE_HOUR",
        now=now,
    )
    assert stale.status == "stale" and stale.score is None
    thin = assess_opportunity(
        reading,
        eligible=True,
        spread_bps=Decimal("5"),
        volume_24h=Decimal("1000"),
        snapshot_at=now,
        candle_open=series[-1].start,
        granularity="ONE_HOUR",
        now=now,
    )
    assert thin.status == "thin_volume" and thin.score is None
    wide = assess_opportunity(
        reading,
        eligible=True,
        spread_bps=Decimal("80"),
        volume_24h=Decimal("500000"),
        snapshot_at=now,
        candle_open=series[-1].start,
        granularity="ONE_HOUR",
        now=now,
    )
    assert wide.status == "wide_spread" and wide.score is None
    assert candle_is_fresh(series[-1].start, "ONE_HOUR", now) is True
    assert candle_is_fresh(series[-1].start, "ONE_HOUR", now + timedelta(hours=5)) is False


def test_candle_history_pages_past_the_exchange_cap():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, future=True)()

    class CountingExchange(MockExchange):
        def __init__(self) -> None:
            super().__init__()
            self.limits: list[int] = []

        def get_candles(self, product_id: str, start: str, end: str, granularity: str, limit: int):
            assert limit <= CANDLE_LIMIT_MAX
            self.limits.append(limit)
            return super().get_candles(product_id, start, end, granularity, limit)

    venue = CountingExchange()
    stored = sync_candle_history(db, venue, "SOL-USD", "ONE_HOUR", 400)
    db.commit()
    count = db.scalar(select(func.count()).select_from(OhlcvCandle))
    assert stored == 400
    assert count == 400
    assert len(venue.limits) >= 2
    assert max(venue.limits) <= CANDLE_LIMIT_MAX

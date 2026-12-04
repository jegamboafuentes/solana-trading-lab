"""Rank the whitelist from completed candles. This does not create orders."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.constants import INDICATOR_HISTORY, SCAN_TIMEFRAMES, SCORE_TIMEFRAME, SCORE_WEIGHTS
from app.domain.indicators import indicators_at
from app.domain.money import money_str
from app.domain.scoring import assess_opportunity
from app.domain.time import ensure_utc, utcnow
from app.exchange.base import Exchange
from app.exchange.types import Candle
from app.models import Asset, MarketSnapshot, OhlcvCandle, TechnicalIndicator
from app.services.market import refresh_market, sync_candle_history
from app.services.portfolio import require_settings


def run_scan(db: Session, exchange: Exchange, whitelist: list[str]) -> dict:
    refresh_market(db, exchange, whitelist)
    now = utcnow()
    assets = {asset.symbol: asset for asset in db.scalars(select(Asset)).all()}
    for symbol in whitelist:
        asset = assets.get(symbol)
        if asset is None or not asset.product_id or not asset.eligible:
            continue
        for timeframe in SCAN_TIMEFRAMES:
            sync_candle_history(db, exchange, asset.product_id, timeframe, INDICATOR_HISTORY, now)
            stored = _load_candles(db, asset.product_id, timeframe)
            reading = indicators_at(stored, len(stored) - 1) if stored else None
            if reading is None or not stored:
                continue
            _save_indicator(db, asset.product_id, timeframe, stored[-1].start, reading, now)
    return scanner_payload(db, whitelist, now)


def scanner_payload(db: Session, whitelist: list[str], now: datetime | None = None) -> dict:
    now = now or utcnow()
    db.flush()
    settings = require_settings(db)
    assets = {asset.symbol: asset for asset in db.scalars(select(Asset)).all()}
    snapshots = db.scalars(select(MarketSnapshot).order_by(MarketSnapshot.observed_at.desc(), MarketSnapshot.id.desc())).all()
    latest: dict[str, MarketSnapshot] = {}
    for snap in snapshots:
        if snap.symbol not in latest:
            latest[snap.symbol] = snap

    rows = []
    for symbol in whitelist:
        asset = assets.get(symbol)
        snap = latest.get(symbol)
        product_id = asset.product_id if asset else None
        stored = _load_candles(db, product_id, SCORE_TIMEFRAME) if product_id else []
        reading = indicators_at(stored, len(stored) - 1) if stored else None
        candle_open = stored[-1].start if stored else None
        assessment = assess_opportunity(
            reading,
            eligible=bool(asset and asset.eligible),
            spread_bps=snap.spread_bps if snap else None,
            volume_24h=snap.volume_24h if snap else None,
            snapshot_at=ensure_utc(snap.observed_at) if snap else None,
            candle_open=ensure_utc(candle_open) if candle_open else None,
            granularity=SCORE_TIMEFRAME,
            now=now,
        )
        rows.append(
            {
                "symbol": symbol,
                "product_id": product_id,
                "price": money_str(snap.price) if snap and snap.price is not None else None,
                "change_24h_pct": money_str(snap.price_change_24h_pct) if snap else None,
                "volume_24h": money_str(snap.volume_24h) if snap else None,
                "spread_bps": money_str(snap.spread_bps) if snap else None,
                "eligible": bool(asset and asset.eligible),
                "ineligibility_reasons": list(asset.ineligibility_reasons) if asset else ["not_listed"],
                "observed_at": ensure_utc(snap.observed_at).isoformat() if snap else None,
                "is_mock": bool(snap.is_mock) if snap else settings.data_source == "mock",
                "rsi": money_str(reading.rsi_14) if reading else None,
                "momentum": money_str(reading.roc) if reading else None,
                "ema_21": money_str(reading.ema_21) if reading else None,
                "atr": money_str(reading.atr_14) if reading else None,
                "relative_volume": money_str(reading.relative_volume) if reading else None,
                "support": money_str(reading.support) if reading else None,
                "resistance": money_str(reading.resistance) if reading else None,
                "score": money_str(assessment.score),
                "signal": assessment.bucket,
                "status": assessment.status,
                "rank": None,
                "scored_timeframe": SCORE_TIMEFRAME,
            }
        )

    ranked = sorted(
        (row for row in rows if row["score"] is not None),
        key=lambda row: (Decimal(row["score"]), row["symbol"]),
        reverse=True,
    )
    for place, row in enumerate(ranked, start=1):
        row["rank"] = place
    rows.sort(key=lambda row: (row["rank"] is None, row["rank"] or 0, row["symbol"]))
    return {
        "data_source": "mock" if settings.data_source == "mock" else "coinbase",
        "score_timeframe": SCORE_TIMEFRAME,
        "weights": {key: money_str(value) for key, value in SCORE_WEIGHTS.items()},
        "scoring": (
            "Scores use completed ONE_HOUR candles only. "
            "Weights are momentum 25, volume 20, indicators 20, trend 15, liquidity 10, and risk-adjusted 10. "
            "Ineligible, stale, wide-spread, and thin-volume names stay unscored."
        ),
        "rows": rows,
    }


def _load_candles(db: Session, product_id: str, granularity: str) -> list[Candle]:
    db.flush()
    stored = db.scalars(
        select(OhlcvCandle)
        .where(
            OhlcvCandle.product_id == product_id,
            OhlcvCandle.granularity == granularity,
            OhlcvCandle.is_complete.is_(True),
        )
        .order_by(OhlcvCandle.open_time.asc())
    ).all()
    return [
        Candle(
            start=ensure_utc(row.open_time),
            open=row.open,
            high=row.high,
            low=row.low,
            close=row.close,
            volume=row.volume,
        )
        for row in stored
    ]


def _save_indicator(db: Session, product_id: str, timeframe: str, open_time: datetime, reading, now: datetime) -> None:
    row = db.scalar(
        select(TechnicalIndicator).where(
            TechnicalIndicator.product_id == product_id,
            TechnicalIndicator.timeframe == timeframe,
            TechnicalIndicator.candle_open_time == open_time,
        )
    )
    if row is None:
        row = TechnicalIndicator(product_id=product_id, timeframe=timeframe, candle_open_time=open_time, computed_at=now)
        db.add(row)
    row.rsi_14 = reading.rsi_14
    row.ema_9 = reading.ema_9
    row.ema_21 = reading.ema_21
    row.ema_50 = reading.ema_50
    row.ema_200 = reading.ema_200
    row.macd = reading.macd
    row.macd_signal = reading.macd_signal
    row.macd_hist = reading.macd_hist
    row.bb_upper = reading.bb_upper
    row.bb_middle = reading.bb_middle
    row.bb_lower = reading.bb_lower
    row.atr_14 = reading.atr_14
    row.relative_volume = reading.relative_volume
    row.roc = reading.roc
    row.support = reading.support
    row.resistance = reading.resistance
    row.computed_at = now

"""Run the stored-candle study and save it. The paper book is not changed."""

from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.domain.backtest import ASSUMPTIONS, Gap, performance, replay_book, sample_windows, find_gaps
from app.domain.constants import PAPER_SLIPPAGE_BPS, SCORE_TIMEFRAME
from app.domain.money import money_str
from app.domain.risk import RiskLimits
from app.domain.time import ensure_utc, utcnow
from app.exchange.base import Exchange
from app.exchange.types import Candle
from app.models import Asset, BacktestResult, OhlcvCandle
from app.services.errors import AppError
from app.services.portfolio import require_settings
from app.services.records import write_audit

_BOOKS = (
    ("hold_sol", (), "sol"),
    ("hold_usd", (), "usd"),
    ("momentum", ("momentum",), None),
    ("mean_reversion", ("mean_reversion",), None),
    ("breakout", ("breakout",), None),
    ("combined", ("momentum", "mean_reversion", "breakout"), None),
)


def run_backtest(db: Session, exchange: Exchange) -> dict:
    row = require_settings(db)
    sol = _asset(db, "SOL")
    if sol is None or not sol.product_id:
        raise AppError("no_history", "SOL has no stored product, so there is nothing to replay.", 409)
    candles = _candles(db, sol.product_id)
    if len(candles) < 5:
        raise AppError("no_history", "Store at least five completed SOL candles before running a backtest.", 409)
    fees = exchange.get_fee_summary()
    if fees.taker_fee_rate is None:
        raise AppError("missing_fee", "Coinbase did not return a taker fee, so the backtest will not invent one.", 409)
    windows = sample_windows(len(candles))
    limits = _limits(row)
    gaps = find_gaps(sol.product_id, candles, SCORE_TIMEFRAME)
    for asset in db.scalars(select(Asset).where(Asset.symbol != "SOL")).all():
        if asset.product_id:
            gaps.extend(find_gaps(asset.product_id, _candles(db, asset.product_id), SCORE_TIMEFRAME))
    db.execute(delete(BacktestResult))
    now = utcnow()
    books = []
    for key, strategies, hold in _BOOKS:
        windows_payload = []
        for window in windows:
            replay = replay_book(
                candles,
                window,
                strategies,
                limits=limits,
                fee_rate=fees.taker_fee_rate,
                starting_sol=row.paper_starting_sol,
                granularity=SCORE_TIMEFRAME,
                hold=hold,
            )
            metrics = performance(
                replay,
                infrastructure_cost=row.infrastructure_cost_usd,
                ai_cost=row.ai_cost_usd,
            )
            start = ensure_utc(candles[window.start_index].start)
            end = ensure_utc(candles[window.end_index - 1].start)
            db.add(
                BacktestResult(
                    strategy_key=key,
                    window_start=start,
                    window_end=end,
                    starting_capital=metrics["starting_capital"],
                    ending_capital=metrics["ending_capital"],
                    metrics={"window": window.name, **_jsonable(metrics)},
                    created_at=now,
                )
            )
            windows_payload.append({"name": window.name, "start": start.isoformat(), "end": end.isoformat(), "metrics": _jsonable(metrics)})
        books.append({"strategy_key": key, "windows": windows_payload})
    write_audit(db, "backtest_completed", {"books": len(books), "gaps": len(gaps)})
    return _payload(fees.taker_fee_rate, gaps, books)


def latest_backtest(db: Session) -> dict:
    rows = db.scalars(select(BacktestResult).order_by(BacktestResult.id.asc())).all()
    books: dict[str, dict] = {}
    for row in rows:
        book = books.setdefault(row.strategy_key, {"strategy_key": row.strategy_key, "windows": []})
        book["windows"].append(
            {
                "name": row.metrics.get("window"),
                "start": ensure_utc(row.window_start).isoformat(),
                "end": ensure_utc(row.window_end).isoformat(),
                "metrics": {key: value for key, value in row.metrics.items() if key != "window"},
            }
        )
    return _payload(None, [], list(books.values())) if books else {"assumptions": list(ASSUMPTIONS), "gaps": [], "books": []}


def _payload(fee_rate: Decimal | None, gaps: list[Gap], books: list[dict]) -> dict:
    return {
        "timeframe": SCORE_TIMEFRAME,
        "fee_rate": money_str(fee_rate),
        "slippage_bps": money_str(PAPER_SLIPPAGE_BPS),
        "assumptions": list(ASSUMPTIONS),
        "gaps": [
            {
                "product_id": gap.product_id,
                "after": gap.after.isoformat(),
                "before": gap.before.isoformat(),
                "missing_bars": gap.missing_bars,
            }
            for gap in gaps
        ],
        "books": books,
    }


def _jsonable(metrics: dict) -> dict:
    converted = {}
    for key, value in metrics.items():
        if isinstance(value, Decimal):
            converted[key] = money_str(value)
        else:
            converted[key] = value
    return converted


def _candles(db: Session, product_id: str) -> list[Candle]:
    rows = db.scalars(
        select(OhlcvCandle)
        .where(
            OhlcvCandle.product_id == product_id,
            OhlcvCandle.granularity == SCORE_TIMEFRAME,
            OhlcvCandle.is_complete.is_(True),
        )
        .order_by(OhlcvCandle.open_time.asc())
    ).all()
    return [
        Candle(
            start=ensure_utc(item.open_time),
            open=item.open,
            high=item.high,
            low=item.low,
            close=item.close,
            volume=item.volume,
        )
        for item in rows
    ]


def _asset(db: Session, symbol: str) -> Asset | None:
    return db.scalar(select(Asset).where(Asset.symbol == symbol))


def _limits(row) -> RiskLimits:
    return RiskLimits(
        emergency_stop=False,
        block_new_entries=False,
        max_position_allocation_pct=row.max_position_allocation_pct,
        max_capital_allocation_pct=row.max_capital_allocation_pct,
        max_open_positions=row.max_open_positions,
        max_daily_loss_pct=row.max_daily_loss_pct,
        max_drawdown_pct=row.max_drawdown_pct,
        cooldown_seconds=row.trade_cooldown_seconds,
        max_spread_bps=Decimal("50"),
        stop_loss_pct=row.stop_loss_pct,
        take_profit_pct=row.take_profit_pct,
    )

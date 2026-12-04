"""One paper cycle. Signals and fills stay in this database.

Coinbase is read for candles, prices, and the taker fee. No order method is called.
"""

import hashlib
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.constants import (
    ABNORMAL_MOVE_PCT,
    GRANULARITY_SECONDS,
    INDICATOR_HISTORY,
    MAX_SPREAD_BPS,
    PAPER_SLIPPAGE_BPS,
    SCORE_TIMEFRAME,
)
from app.domain.indicators import indicators_at
from app.domain.money import money_str
from app.domain.paper import fill_price, settle_fill
from app.domain.risk import OrderIntent, RiskLimits, review_order
from app.domain.scoring import candle_is_fresh, snapshot_is_fresh
from app.domain.strategies import BUY, HOLD, NO_TRADE, SELL, decide
from app.services.intelligence import consider, mark_model_decision, model_client
from app.domain.time import ensure_utc, utcnow
from app.domain.valuation import Holding, value_holdings
from app.exchange.base import Exchange
from app.models import Asset, MarketSnapshot, Order, PaperBalance, PortfolioSnapshot, Position, StrategyConfiguration, Trade, TradingSignal
from app.services.errors import AppError
from app.services.market import latest_prices, refresh_market, sync_candle_history
from app.services.portfolio import mark_paper, require_settings
from app.services.records import write_audit, write_risk
from app.services.scan import _load_candles

_HUNDRED = Decimal("100")
_ZERO = Decimal("0")
_RULES = ("momentum", "mean_reversion", "breakout")


def run_paper_cycle(db: Session, exchange: Exchange) -> dict:
    row = require_settings(db)
    if row.trading_mode != "paper" or row.live_trading_enabled:
        raise AppError("paper_only", "This cycle only fills the paper book.", 409)
    if row.emergency_stop:
        now = utcnow()
        row.last_cycle_at = now
        row.updated_at = now
        write_audit(db, "paper_cycle_halted", {"reason": "emergency_stop"})
        return _payload(halted="emergency_stop", signals=[], fills=[], now=now)

    refresh_market(db, exchange, list(row.token_whitelist))
    # Snapshots are stamped during the refresh. Judge freshness after that clock, or a brand-new snapshot looks like it is in the future.
    now = utcnow()
    fees = exchange.get_fee_summary()
    fee_rate = fees.taker_fee_rate
    prices = latest_prices(db)
    if fee_rate is None:
        row.last_cycle_at = now
        row.updated_at = now
        write_audit(db, "paper_cycle_halted", {"reason": "missing_fee"})
        return _payload(halted="missing_fee", signals=[], fills=[], now=now)

    enabled_rows = db.scalars(select(StrategyConfiguration).where(StrategyConfiguration.enabled.is_(True))).all()
    enabled = [item.strategy_key for item in enabled_rows if item.strategy_key in _RULES]
    ai_on = any(item.strategy_key == "ai_assisted" for item in enabled_rows)
    client = model_client() if ai_on else None
    limits = _limits(row)
    signals: list[dict] = []
    fills: list[dict] = []
    stale = False
    assets = {asset.symbol: asset for asset in db.scalars(select(Asset)).all()}
    for symbol in row.token_whitelist:
        asset = assets.get(symbol)
        if asset is None or not asset.eligible or not asset.product_id:
            continue
        sync_candle_history(db, exchange, asset.product_id, SCORE_TIMEFRAME, INDICATOR_HISTORY, now)
        candles = _load_candles(db, asset.product_id, SCORE_TIMEFRAME)
        reading = indicators_at(candles, len(candles) - 1) if candles else None
        snap = _latest_snapshot(db, symbol)
        if not _market_is_usable(snap, candles, now):
            stale = True
            for key in enabled:
                signals.append(_record_signal(db, asset.product_id, key, NO_TRADE, "The market snapshot or candle is stale.", None, now))
            if ai_on:
                signals.append(
                    _record_signal(db, asset.product_id, "ai_assisted", NO_TRADE, "The market snapshot or candle is stale.", None, now)
                )
            continue
        asset_limits = _circuit_limits(db, limits, snap, symbol)
        _apply_protection(db, asset, snap, fee_rate, asset_limits, prices, signals, fills, now)
        rule_rows: list[dict] = []
        for key in enabled:
            decision = decide(key, candles, reading)
            if decision.action in {HOLD, NO_TRADE}:
                recorded = _record_signal(db, asset.product_id, key, decision.action, decision.reason, None, now)
                signals.append(recorded)
                rule_rows.append(recorded)
                continue
            fill = _try_order(
                db,
                asset,
                snap,
                decision.strategy_key,
                decision.action,
                decision.reason,
                "exit" if decision.action == SELL else "entry",
                False,
                fee_rate,
                asset_limits,
                prices,
                candles[-1].start,
                now,
            )
            signals.append(fill["signal"])
            rule_rows.append(fill["signal"])
            if fill["order"] is not None:
                fills.append(fill["order"])
        if ai_on:
            _consider_model(
                db, row, client, asset, snap, reading, rule_rows, fee_rate, asset_limits, prices, candles[-1].start, now, signals, fills
            )
    if stale:
        write_risk(
            db,
            "warning",
            "stale_market",
            "A market snapshot or candle is stale. That asset was skipped for this cycle.",
            {},
        )
    mark_paper(db, row, latest_prices(db), exchange.is_mock, now)
    row.last_cycle_at = now
    row.updated_at = now
    write_audit(db, "paper_cycle_completed", {"signals": len(signals), "fills": len(fills)})
    return _payload(halted=None, signals=signals, fills=fills, now=now)


def _consider_model(db, row, client, asset, snap, reading, rules, fee_rate, limits, prices, stamp, now, signals, fills) -> None:
    if client is None:
        signals.append(
            _record_signal(
                db,
                asset.product_id,
                "ai_assisted",
                NO_TRADE,
                "The model is off until GEMINI_API_KEY is set.",
                None,
                now,
            )
        )
        return
    context = {
        "close": None if reading is None else reading.close,
        "rsi_14": None if reading is None else reading.rsi_14,
        "ema_9": None if reading is None else reading.ema_9,
        "ema_21": None if reading is None else reading.ema_21,
        "roc": None if reading is None else reading.roc,
        "spread_bps": None if snap is None else snap.spread_bps,
    }
    try:
        advice = consider(
            db,
            row,
            client,
            symbol=asset.symbol,
            product_id=asset.product_id,
            context=context,
            rules=rules,
        )
    except AppError:
        signals.append(
            _record_signal(db, asset.product_id, "ai_assisted", NO_TRADE, "The model request failed. No order was sent.", False, now)
        )
        return
    if advice["action"] in {HOLD, NO_TRADE}:
        mark_model_decision(db, advice["analysis_id"], "hold" if advice["action"] == HOLD else "invalid_response")
        signals.append(_record_signal(db, asset.product_id, "ai_assisted", advice["action"], advice["reason"], None, now))
        return
    fill = _try_order(
        db,
        asset,
        snap,
        "ai_assisted",
        advice["action"],
        advice["reason"],
        "exit" if advice["action"] == SELL else "entry",
        False,
        fee_rate,
        limits,
        prices,
        stamp,
        now,
    )
    signal = fill["signal"]
    decision = "accepted" if signal["accepted_by_risk"] else str(signal["reason"])
    mark_model_decision(db, advice["analysis_id"], decision)
    signals.append(signal)
    if fill["order"] is not None:
        fills.append(fill["order"])


def list_positions(db: Session) -> list[dict]:
    rows = db.scalars(
        select(Position).where(Position.mode == "paper", Position.status == "open").order_by(Position.opened_at.desc())
    ).all()
    return [_position_payload(row) for row in rows]


def list_history(db: Session) -> dict:
    trades = db.scalars(select(Trade).where(Trade.mode == "paper").order_by(Trade.executed_at.desc()).limit(50)).all()
    signals = db.scalars(select(TradingSignal).where(TradingSignal.mode == "paper").order_by(TradingSignal.created_at.desc()).limit(50)).all()
    return {
        "trades": [
            {
                "product_id": item.product_id,
                "side": item.side,
                "quantity": money_str(item.quantity),
                "price": money_str(item.price),
                "fee": money_str(item.fee),
                "realized_pnl": money_str(item.realized_pnl),
                "strategy_key": item.strategy_key,
                "reason": item.reason,
                "executed_at": ensure_utc(item.executed_at).isoformat(),
            }
            for item in trades
        ],
        "signals": [
            {
                "product_id": item.product_id,
                "strategy_key": item.strategy_key,
                "signal": item.signal,
                "reason": item.reason,
                "accepted_by_risk": item.accepted_by_risk,
                "created_at": ensure_utc(item.created_at).isoformat(),
            }
            for item in signals
        ],
    }


def _apply_protection(db, asset, snap, fee_rate, limits, prices, signals, fills, now) -> None:
    positions = db.scalars(
        select(Position).where(
            Position.mode == "paper",
            Position.status == "open",
            Position.product_id == asset.product_id,
        )
    ).all()
    mark = snap.price
    if mark is None:
        return
    for position in positions:
        kind = None
        reason = None
        if position.stop_loss_price is not None and mark <= position.stop_loss_price:
            kind, reason = "stop", "Mark reached the stop-loss instruction."
        elif position.take_profit_price is not None and mark >= position.take_profit_price:
            kind, reason = "take", "Mark reached the take-profit instruction."
        if kind is None or reason is None:
            continue
        opened = ensure_utc(position.opened_at)
        result = _try_order(
            db,
            asset,
            snap,
            position.strategy_key,
            SELL,
            reason,
            kind,
            True,
            fee_rate,
            limits,
            prices,
            opened,
            now,
            requested=position.quantity,
        )
        signals.append(result["signal"])
        if result["order"] is not None:
            fills.append(result["order"])


def _try_order(
    db,
    asset,
    snap,
    strategy_key,
    side,
    reason,
    kind,
    is_exit,
    fee_rate,
    limits,
    prices,
    stamp,
    now,
    requested: Decimal | None = None,
) -> dict:
    price = fill_price(side, bid=snap.bid, ask=snap.ask, mid=snap.price, slippage_bps=PAPER_SLIPPAGE_BPS)
    quote = asset.quote_currency or "USD"
    base_balance = _balance(db, asset.symbol, now)
    quote_balance = _balance(db, quote, now)
    if price is None or snap.price is None:
        signal = _record_signal(db, asset.product_id, strategy_key, side, "No bid, ask, or mark is available.", False, now)
        return {"signal": signal, "order": None}
    book = _book(db, prices)
    equity = book.total if book.total is not None else _ZERO
    open_rows = _open_positions(db)
    product_positions = [item for item in open_rows if item.product_id == asset.product_id and item.strategy_key == strategy_key]
    position = product_positions[0] if product_positions else None
    if requested is None:
        requested = _default_quantity(side, position, base_balance.quantity, equity, snap.price, limits)
    id_stamp = now if kind in {"stop", "take"} else _candle_bucket(stamp)
    client_id = _client_order_id(strategy_key, asset.product_id, id_stamp, side, kind)
    existing_notional = base_balance.quantity * snap.price
    intent = OrderIntent(
        side=side,
        requested_quantity=requested,
        price=price,
        fee_rate=fee_rate,
        is_exit=is_exit or side == SELL,
        opens_new_position=side == BUY and position is None,
        duplicate=db.scalar(select(Order.id).where(Order.client_order_id == client_id)) is not None,
        spread_bps=snap.spread_bps,
        base_available=base_balance.quantity,
        quote_available=quote_balance.quantity,
        base_increment=asset.base_increment,
        base_min_size=asset.base_min_size,
        quote_min_size=asset.quote_min_size,
        existing_position_notional=existing_notional,
        invested_notional=book.invested or _ZERO,
        equity=equity,
        peak_equity=_peak_equity(db, equity),
        day_start_equity=_day_start_equity(db, equity, now),
        open_positions=len(open_rows),
        last_order_at=_last_order_at(db, asset.product_id),
        now=now,
    )
    verdict = review_order(intent, limits)
    if not verdict.allowed:
        signal = _record_signal(db, asset.product_id, strategy_key, side, verdict.reason, False, now)
        return {"signal": signal, "order": None}
    settled = settle_fill(side, verdict.quantity, price, fee_rate, base_balance.average_entry_price)
    if quote_balance.quantity + settled.quote_delta < 0 or base_balance.quantity + settled.base_delta < 0:
        signal = _record_signal(db, asset.product_id, strategy_key, side, "insufficient_balance", False, now)
        return {"signal": signal, "order": None}
    _apply_balances(base_balance, quote_balance, settled, now)
    settings = require_settings(db)
    settings.paper_fees_usd += settled.fee
    settings.paper_realized_pnl_usd += settled.realized_pnl
    order = Order(
        client_order_id=client_id,
        exchange_order_id=None,
        product_id=asset.product_id,
        side=side,
        order_type="market",
        status="filled",
        requested_quantity=requested,
        requested_quote=None,
        limit_price=None,
        filled_quantity=settled.quantity,
        average_fill_price=settled.price,
        fee=settled.fee,
        strategy_key=strategy_key,
        reason=reason,
        mode="paper",
        created_at=now,
        updated_at=now,
    )
    db.add(order)
    db.flush()
    db.add(
        Trade(
            order_id=order.id,
            exchange_trade_id=None,
            product_id=asset.product_id,
            side=side,
            quantity=settled.quantity,
            price=settled.price,
            fee=settled.fee,
            realized_pnl=settled.realized_pnl,
            strategy_key=strategy_key,
            reason=reason,
            mode="paper",
            executed_at=now,
        )
    )
    _update_position(db, asset, strategy_key, side, settled.quantity, settled.price, limits, now)
    db.flush()
    shown = reason if verdict.reason == "accepted" else verdict.reason
    signal = _record_signal(db, asset.product_id, strategy_key, side, shown, True, now)
    return {
        "signal": signal,
        "order": {
            "client_order_id": client_id,
            "product_id": asset.product_id,
            "side": side,
            "quantity": money_str(settled.quantity),
            "price": money_str(settled.price),
            "fee": money_str(settled.fee),
            "realized_pnl": money_str(settled.realized_pnl),
            "strategy_key": strategy_key,
            "partial": verdict.reason == "partial_fill",
        },
    }


def _default_quantity(side, position, base_qty, equity, mark, limits) -> Decimal:
    slot = _ZERO if mark <= 0 else equity * limits.max_position_allocation_pct / _HUNDRED / mark
    if side == SELL and position is not None:
        return position.quantity
    if side == SELL:
        return min(base_qty, slot)
    return slot


def _update_position(db, asset, strategy_key, side, quantity, price, limits, now) -> None:
    position = db.scalar(
        select(Position).where(
            Position.mode == "paper",
            Position.status == "open",
            Position.product_id == asset.product_id,
            Position.strategy_key == strategy_key,
        )
    )
    if side == BUY:
        if position is None:
            db.add(
                Position(
                    product_id=asset.product_id,
                    asset_symbol=asset.symbol,
                    quantity=quantity,
                    entry_price=price,
                    stop_loss_price=_stop(price, limits),
                    take_profit_price=_target(price, limits),
                    strategy_key=strategy_key,
                    status="open",
                    mode="paper",
                    opened_at=now,
                    closed_at=None,
                )
            )
            return
        total = position.quantity + quantity
        position.entry_price = (position.quantity * position.entry_price + quantity * price) / total
        position.quantity = total
        position.stop_loss_price = _stop(position.entry_price, limits)
        position.take_profit_price = _target(position.entry_price, limits)
        return
    if position is None:
        return
    position.quantity -= quantity
    if position.quantity <= 0:
        position.quantity = _ZERO
        position.status = "closed"
        position.closed_at = now


def _apply_balances(base, quote, settled, now) -> None:
    if settled.base_delta > 0:
        old_qty = base.quantity
        old_entry = base.average_entry_price
        if old_qty <= 0 or old_entry is None:
            base.average_entry_price = settled.price
        else:
            base.average_entry_price = (old_qty * old_entry + settled.quantity * settled.price) / (old_qty + settled.quantity)
    base.quantity += settled.base_delta
    if base.quantity == 0:
        base.average_entry_price = None
    base.updated_at = now
    quote.quantity += settled.quote_delta
    quote.updated_at = now


def _circuit_limits(db, limits: RiskLimits, snap: MarketSnapshot | None, symbol: str) -> RiskLimits:
    change = None if snap is None else snap.price_change_24h_pct
    if change is None or abs(change) <= ABNORMAL_MOVE_PCT:
        return limits
    write_risk(
        db,
        "warning",
        "abnormal_market",
        f"{symbol} moved more than {ABNORMAL_MOVE_PCT} percent in 24 hours. New entries stay off for this cycle.",
        {"symbol": symbol},
    )
    return replace(limits, block_new_entries=True, entry_block_reason="abnormal_market")


def _record_signal(db, product_id, strategy_key, action, reason, accepted, now, mode: str = "paper") -> dict:
    db.add(
        TradingSignal(
            product_id=product_id,
            strategy_key=strategy_key,
            signal=action,
            score=None,
            confidence=None,
            reason=reason,
            accepted_by_risk=accepted,
            mode=mode,
            created_at=now,
        )
    )
    return {
        "product_id": product_id,
        "strategy_key": strategy_key,
        "signal": action,
        "reason": reason,
        "accepted_by_risk": accepted,
    }


def _limits(row) -> RiskLimits:
    return RiskLimits(
        emergency_stop=False,
        block_new_entries=row.reconciliation_ok is False,
        max_position_allocation_pct=row.max_position_allocation_pct,
        max_capital_allocation_pct=row.max_capital_allocation_pct,
        max_open_positions=row.max_open_positions,
        max_daily_loss_pct=row.max_daily_loss_pct,
        max_drawdown_pct=row.max_drawdown_pct,
        cooldown_seconds=row.trade_cooldown_seconds,
        max_spread_bps=MAX_SPREAD_BPS,
        stop_loss_pct=row.stop_loss_pct,
        take_profit_pct=row.take_profit_pct,
    )


def _book(db, prices):
    holdings = [
        Holding(
            asset=item.asset,
            quantity=item.quantity,
            is_cash=item.asset in {"USD", "USDC"},
            average_entry_price=item.average_entry_price,
            available=item.quantity,
            hold=_ZERO,
        )
        for item in db.scalars(select(PaperBalance)).all()
    ]
    return value_holdings(holdings, prices)


def _balance(db, asset: str, now: datetime) -> PaperBalance:
    row = db.get(PaperBalance, asset)
    if row is None:
        row = PaperBalance(asset=asset, quantity=_ZERO, average_entry_price=None, created_at=now, updated_at=now)
        db.add(row)
        db.flush()
    return row


def _latest_snapshot(db, symbol: str) -> MarketSnapshot | None:
    return db.scalar(
        select(MarketSnapshot)
        .where(MarketSnapshot.symbol == symbol)
        .order_by(MarketSnapshot.observed_at.desc(), MarketSnapshot.id.desc())
    )


def _market_is_usable(snap, candles, now) -> bool:
    if snap is None or not candles or snap.price is None:
        return False
    return snapshot_is_fresh(ensure_utc(snap.observed_at), now) and candle_is_fresh(
        ensure_utc(candles[-1].start), SCORE_TIMEFRAME, now
    )


def _open_positions(db) -> list[Position]:
    return list(db.scalars(select(Position).where(Position.mode == "paper", Position.status == "open")).all())


def _peak_equity(db, equity: Decimal) -> Decimal:
    values = [
        value
        for value in db.scalars(select(PortfolioSnapshot.total_value).where(PortfolioSnapshot.source == "paper")).all()
        if value is not None
    ]
    values.append(equity)
    return max(values)


def _day_start_equity(db, equity: Decimal, now: datetime) -> Decimal:
    cutoff = now - timedelta(hours=24)
    prior = [
        snap
        for snap in db.scalars(select(PortfolioSnapshot).where(PortfolioSnapshot.source == "paper")).all()
        if snap.total_value is not None and ensure_utc(snap.observed_at) <= cutoff
    ]
    if not prior:
        settings = require_settings(db)
        return settings.paper_starting_capital_usd or equity
    return max(prior, key=lambda snap: ensure_utc(snap.observed_at)).total_value or equity


def _last_order_at(db, product_id: str) -> datetime | None:
    times = [
        ensure_utc(stamp)
        for stamp in db.scalars(
            select(Order.created_at).where(Order.mode == "paper", Order.product_id == product_id)
        ).all()
    ]
    return max(times) if times else None


def _candle_bucket(stamp: datetime) -> datetime:
    stamp = ensure_utc(stamp)
    seconds = GRANULARITY_SECONDS[SCORE_TIMEFRAME]
    floored = int(stamp.timestamp()) // seconds * seconds
    return datetime.fromtimestamp(floored, tz=timezone.utc)


def _client_order_id(strategy: str, product: str, stamp: datetime, side: str, kind: str) -> str:
    raw = f"paper-{strategy}-{product}-{int(ensure_utc(stamp).timestamp())}-{side[:1]}-{kind}"
    if len(raw) <= 64:
        return raw
    digest = hashlib.sha256(raw.encode()).hexdigest()[:16]
    return f"paper-{int(ensure_utc(stamp).timestamp())}-{digest}"


def _stop(price: Decimal, limits: RiskLimits) -> Decimal:
    return price * (Decimal("1") - limits.stop_loss_pct / _HUNDRED)


def _target(price: Decimal, limits: RiskLimits) -> Decimal:
    return price * (Decimal("1") + limits.take_profit_pct / _HUNDRED)


def _position_payload(row: Position) -> dict:
    return {
        "product_id": row.product_id,
        "asset": row.asset_symbol,
        "strategy_key": row.strategy_key,
        "quantity": money_str(row.quantity),
        "entry_price": money_str(row.entry_price),
        "stop_loss_price": money_str(row.stop_loss_price),
        "take_profit_price": money_str(row.take_profit_price),
        "opened_at": ensure_utc(row.opened_at).isoformat(),
    }


def _payload(halted: str | None, signals: list[dict], fills: list[dict], now: datetime) -> dict:
    return {
        "mode": "paper",
        "live_trading_enabled": False,
        "halted": halted,
        "ran_at": now.isoformat(),
        "note": "Paper fills stay in this lab. Coinbase is not sent an order.",
        "signals": signals,
        "fills": fills,
    }

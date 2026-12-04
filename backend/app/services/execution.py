"""Live order submission.

The order row is stored before any venue call. A retry reads the venue for
that client order id and does not place a second order. This module is not
used by the paper cycle. The worker calls it only after live mode is confirmed
and this process is allowed to submit.
"""

import hashlib
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.domain.indicators import indicators_at
from app.domain.money import money_str
from app.domain.paper import fill_price
from app.domain.risk import OrderIntent, review_order
from app.domain.strategies import BUY, HOLD, NO_TRADE, SELL, decide
from app.domain.time import ensure_utc, utcnow
from app.domain.valuation import Holding, value_holdings
from app.exchange.base import Exchange
from app.exchange.types import OrderRequest
from app.models import Asset, Order, PaperBalance, Position, StrategyConfiguration, Trade
from app.services.cycle import (
    _candle_bucket,
    _circuit_limits,
    _latest_snapshot,
    _limits,
    _market_is_usable,
    _record_signal,
)
from app.domain.intelligence import agreed_action
from app.services.errors import AppError
from app.services.intelligence import active_model_clients, consider, mark_model_decision
from app.services.market import latest_prices, refresh_market, sync_candle_history
from app.services.portfolio import require_settings
from app.services.records import write_audit
from app.services.scan import _load_candles
from app.domain.constants import INDICATOR_HISTORY, PAPER_SLIPPAGE_BPS, SCORE_TIMEFRAME

_ZERO = Decimal("0")
_HUNDRED = Decimal("100")
_RULES = ("momentum", "mean_reversion", "breakout")

_MESSAGES = {
    "emergency_stop": "The emergency stop is on.",
    "live_disabled": "Live trading is not confirmed.",
    "submission_disabled": "This process cannot submit Coinbase orders.",
    "transfer_permission": "This API key can transfer funds. Live trading stays off.",
    "missing_trade_permission": "The API key cannot trade. Live mode stays off.",
    "missing_view_permission": "The API key needs view permission.",
    "books_unreconciled": "Portfolio quantities do not match. Live mode stays off.",
    "portfolio_not_selected": "Select the trading portfolio first.",
    "confirmation_required": "Confirm the portfolio capital and the risk limits.",
}


def live_block_reason(row, exchange: Exchange, settings: Settings) -> str | None:
    if row.emergency_stop:
        return "emergency_stop"
    if row.trading_mode != "live" or not row.live_trading_enabled:
        return "live_disabled"
    if not exchange.is_mock and not settings.coinbase_order_submission:
        return "submission_disabled"
    if not exchange.is_mock and not getattr(exchange, "orders_enabled", False):
        return "submission_disabled"
    permissions = exchange.get_key_permissions()
    if permissions.can_transfer:
        return "transfer_permission"
    if not permissions.can_trade:
        return "missing_trade_permission"
    if not permissions.can_view:
        return "missing_view_permission"
    if row.reconciliation_ok is not True:
        return "books_unreconciled"
    if not row.portfolio_uuid:
        return "portfolio_not_selected"
    return None


def confirm_live(
    db: Session,
    exchange: Exchange,
    settings: Settings,
    portfolio_uuid: str,
    acknowledge_capital: bool,
    acknowledge_risk: bool,
) -> dict:
    row = require_settings(db)
    if not acknowledge_capital or not acknowledge_risk:
        raise AppError("confirmation_required", _MESSAGES["confirmation_required"], 409)
    if row.emergency_stop:
        raise AppError("emergency_stop", _MESSAGES["emergency_stop"], 409)
    if row.portfolio_uuid != portfolio_uuid:
        raise AppError("portfolio_not_selected", "Select that portfolio before confirming it.", 409)
    if not exchange.is_mock and not settings.coinbase_order_submission:
        raise AppError("submission_disabled", _MESSAGES["submission_disabled"], 409)
    permissions = exchange.get_key_permissions()
    if permissions.can_transfer:
        raise AppError("transfer_permission", _MESSAGES["transfer_permission"], 409)
    if not permissions.can_trade or not permissions.can_view:
        raise AppError("missing_trade_permission", _MESSAGES["missing_trade_permission"], 409)
    if row.reconciliation_ok is not True:
        raise AppError("books_unreconciled", _MESSAGES["books_unreconciled"], 409)
    row.trading_mode = "live"
    row.live_trading_enabled = True
    row.updated_at = utcnow()
    write_audit(db, "live_trading_confirmed", {"portfolio_uuid": portfolio_uuid})
    db.commit()
    return {
        "trading_mode": "live",
        "live_trading_enabled": True,
        "order_submission": bool(settings.coinbase_order_submission or exchange.is_mock),
    }


def submit_live_order(db: Session, exchange: Exchange, settings: Settings, request: OrderRequest) -> dict:
    row = require_settings(db)
    reason = live_block_reason(row, exchange, settings)
    if reason:
        raise AppError("live_orders_blocked", _MESSAGES[reason], 409)
    existing = db.scalar(select(Order).where(Order.client_order_id == request.client_order_id))
    now = utcnow()
    if existing is None:
        existing = Order(
            client_order_id=request.client_order_id,
            exchange_order_id=None,
            product_id=request.product_id,
            side=request.side,
            order_type="market",
            status="pending_submit",
            requested_quantity=request.base_size,
            requested_quote=request.quote_size,
            limit_price=None,
            filled_quantity=_ZERO,
            average_fill_price=None,
            fee=_ZERO,
            strategy_key=None,
            reason=None,
            mode="live",
            created_at=now,
            updated_at=now,
        )
        db.add(existing)
        db.commit()
    if existing.status == "preview_rejected":
        return _outcome(existing, placed=False, adopted=False, preview_rejected=True)
    remote = exchange.find_order_by_client_id(request.portfolio_uuid, request.client_order_id)
    if remote is not None:
        _attach(existing, remote)
        db.commit()
        return _outcome(existing, placed=False, adopted=True, preview_rejected=False)
    preview = exchange.preview_market_order(request)
    if not preview.accepted:
        existing.status = "preview_rejected"
        existing.reason = ", ".join(preview.errors) or "preview_rejected"
        existing.updated_at = utcnow()
        db.commit()
        return _outcome(existing, placed=False, adopted=False, preview_rejected=True)
    placed = exchange.place_market_order(request)
    _attach(existing, placed)
    db.commit()
    return _outcome(existing, placed=True, adopted=False, preview_rejected=False)


def cancel_live_order(db: Session, exchange: Exchange, settings: Settings, client_order_id: str) -> dict:
    row = require_settings(db)
    reason = live_block_reason(row, exchange, settings)
    if reason:
        raise AppError("live_orders_blocked", _MESSAGES[reason], 409)
    order = db.scalar(select(Order).where(Order.client_order_id == client_order_id, Order.mode == "live"))
    if order is None or not order.exchange_order_id:
        raise AppError("order_not_found", "No venue order is stored for that client order id.", 404)
    cancelled = exchange.cancel_orders((order.exchange_order_id,))
    if order.exchange_order_id in cancelled:
        order.status = "cancel_requested"
        order.updated_at = utcnow()
        db.commit()
    return {"client_order_id": client_order_id, "cancelled": list(cancelled)}


def run_live_cycle(db: Session, exchange: Exchange, settings: Settings) -> dict:
    row = require_settings(db)
    reason = live_block_reason(row, exchange, settings)
    now = utcnow()
    if reason:
        row.bot_status = "halted"
        row.last_cycle_at = now
        row.updated_at = now
        write_audit(db, "live_cycle_blocked", {"reason": reason})
        return {"mode": "live", "halted": reason, "placed": False, "signals": [], "fills": []}
    refresh_market(db, exchange, list(row.token_whitelist))
    now = utcnow()
    fees = exchange.get_fee_summary()
    if fees.taker_fee_rate is None or row.portfolio_uuid is None:
        row.bot_status = "halted"
        row.last_cycle_at = now
        return {"mode": "live", "halted": "missing_fee", "placed": False, "signals": [], "fills": []}
    accounts = exchange.list_accounts(row.portfolio_uuid)
    held_outside_whitelist = [
        line.asset
        for line in accounts
        if line.total > 0 and line.asset not in {"USD", "USDC"} and line.asset not in row.token_whitelist
    ]
    if held_outside_whitelist:
        refresh_market(db, exchange, held_outside_whitelist, as_whitelist=False)
    db.flush()
    prices = latest_prices(db)
    book = value_holdings(
        [Holding(line.asset, line.total, line.is_cash, line.average_entry_price, line.available, line.hold) for line in accounts],
        prices,
    )
    if book.total is None:
        row.bot_status = "halted"
        row.last_cycle_at = now
        return {"mode": "live", "halted": "missing_price", "placed": False, "signals": [], "fills": []}
    enabled_rows = db.scalars(select(StrategyConfiguration).where(StrategyConfiguration.enabled.is_(True))).all()
    enabled = [item.strategy_key for item in enabled_rows if item.strategy_key in _RULES]
    ai_on = any(item.strategy_key == "ai_assisted" for item in enabled_rows)
    advice_clients = active_model_clients(settings, gemini_model=row.gemini_model) if ai_on else []
    limits = _limits(row)
    signals: list[dict] = []
    fills: list[dict] = []
    placed_any = False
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
            for key in enabled:
                signals.append(
                    _record_signal(db, asset.product_id, key, NO_TRADE, "The market snapshot or candle is stale.", None, now, "live")
                )
            if ai_on:
                signals.append(
                    _record_signal(db, asset.product_id, "ai_assisted", NO_TRADE, "The market snapshot or candle is stale.", None, now, "live")
                )
            continue
        asset_limits = _circuit_limits(db, limits, snap, symbol)
        base_qty = _qty(accounts, symbol)
        quote_qty = _qty(accounts, "USD") + _qty(accounts, "USDC")
        _live_protection(
            db, exchange, settings, row.portfolio_uuid, asset, snap, fees.taker_fee_rate, asset_limits, book, base_qty, quote_qty, signals, fills, now
        )
        rule_rows: list[dict] = []
        for key in enabled:
            decision = decide(key, candles, reading)
            if decision.action in {HOLD, NO_TRADE}:
                recorded = _record_signal(db, asset.product_id, key, decision.action, decision.reason, None, now, "live")
                signals.append(recorded)
                rule_rows.append(recorded)
                continue
            outcome = _attempt(
                db,
                exchange,
                settings,
                row.portfolio_uuid,
                asset,
                snap,
                decision.strategy_key,
                decision.action,
                decision.reason,
                "exit" if decision.action == SELL else "entry",
                decision.action == SELL,
                fees.taker_fee_rate,
                asset_limits,
                book,
                base_qty,
                quote_qty,
                candles[-1].start,
                now,
                None,
            )
            signals.append(outcome["signal"])
            rule_rows.append(outcome["signal"])
            if outcome["fill"] is not None:
                fills.append(outcome["fill"])
                placed_any = True
        if ai_on:
            _advise_live(db, row, advice_clients, asset, snap, reading, rule_rows, now, signals)
    row.bot_status = "running"
    row.last_cycle_at = now
    row.updated_at = now
    write_audit(db, "live_cycle_completed", {"signals": len(signals), "fills": len(fills)})
    return {"mode": "live", "halted": None, "placed": placed_any, "signals": signals, "fills": fills}


def _advise_live(db, row, clients, asset, snap, reading, rules, now, signals) -> None:
    """Store the model review. This function does not submit an order."""
    if not clients:
        signals.append(
            _record_signal(db, asset.product_id, "ai_assisted", "NO_TRADE", "The model is off until GEMINI_API_KEY is set.", None, now, "live")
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
    advices = []
    for client in clients:
        try:
            advices.append(
                consider(db, row, client, symbol=asset.symbol, product_id=asset.product_id, context=context, rules=rules)
            )
        except AppError:
            signals.append(
                _record_signal(db, asset.product_id, "ai_assisted", "NO_TRADE", "The model request failed. No order was sent.", False, now, "live")
            )
            return
    action = agreed_action([item["action"] for item in advices])
    distinct = {item["action"] for item in advices}
    if len(distinct) > 1:
        reason = "The models disagree. No order was sent."
    else:
        reason = advices[0]["reason"]
    for item in advices:
        mark_model_decision(db, item["analysis_id"], "advice_only")
    signals.append(_record_signal(db, asset.product_id, "ai_assisted", action, reason, False, now, "live"))


def review_markets(db: Session, exchange: Exchange) -> dict:
    """Ask the configured models and store the review. No order is submitted."""
    row = require_settings(db)
    refresh_market(db, exchange, list(row.token_whitelist))
    now = utcnow()
    clients = active_model_clients(get_settings(), gemini_model=row.gemini_model)
    enabled = [
        item.strategy_key
        for item in db.scalars(select(StrategyConfiguration).where(StrategyConfiguration.enabled.is_(True))).all()
        if item.strategy_key in _RULES
    ]
    signals: list[dict] = []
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
            signals.append(
                _record_signal(db, asset.product_id, "ai_assisted", "NO_TRADE", "The market snapshot or candle is stale.", None, now, "live")
            )
            continue
        rules = []
        for key in enabled:
            decision = decide(key, candles, reading)
            rules.append({"strategy_key": key, "signal": decision.action, "reason": decision.reason})
        _advise_live(db, row, clients, asset, snap, reading, rules, now, signals)
    return {"mode": "review", "halted": None, "placed": False, "signals": signals, "fills": []}


def _attempt(
    db,
    exchange,
    settings,
    portfolio_uuid,
    asset,
    snap,
    strategy_key,
    side,
    reason,
    kind,
    is_exit,
    fee_rate,
    limits,
    book,
    base_qty,
    quote_qty,
    stamp,
    now,
    requested,
) -> dict:
    price = fill_price(side, bid=snap.bid, ask=snap.ask, mid=snap.price, slippage_bps=PAPER_SLIPPAGE_BPS)
    if price is None or snap.price is None or book.total is None:
        signal = _record_signal(db, asset.product_id, strategy_key, side, "No bid, ask, or mark is available.", False, now, "live")
        return {"signal": signal, "fill": None}
    position = _live_position(db, asset.product_id, strategy_key)
    if requested is None:
        slot = _ZERO if snap.price <= 0 else book.total * limits.max_position_allocation_pct / _HUNDRED / snap.price
        if side == SELL and position is not None:
            requested = position.quantity
        elif side == SELL:
            requested = min(base_qty, slot)
        else:
            requested = slot
    id_stamp = now if kind in {"stop", "take"} else _candle_bucket(stamp)
    client_id = _live_client_id(strategy_key, asset.product_id, id_stamp, side, kind)
    open_rows = list(db.scalars(select(Position).where(Position.mode == "live", Position.status == "open")).all())
    existing_notional = (position.quantity if position is not None else _ZERO) * snap.price
    intent = OrderIntent(
        side=side,
        requested_quantity=requested,
        price=price,
        fee_rate=fee_rate,
        is_exit=is_exit or side == SELL,
        opens_new_position=side == BUY and position is None,
        duplicate=db.scalar(select(Order.id).where(Order.client_order_id == client_id)) is not None,
        spread_bps=snap.spread_bps,
        base_available=base_qty,
        quote_available=quote_qty,
        base_increment=asset.base_increment,
        base_min_size=asset.base_min_size,
        quote_min_size=asset.quote_min_size,
        existing_position_notional=existing_notional,
        invested_notional=book.invested or _ZERO,
        equity=book.total,
        peak_equity=book.total,
        day_start_equity=book.total,
        open_positions=len(open_rows),
        last_order_at=None,
        now=now,
    )
    verdict = review_order(intent, limits)
    if not verdict.allowed:
        signal = _record_signal(db, asset.product_id, strategy_key, side, verdict.reason, False, now, "live")
        return {"signal": signal, "fill": None}
    request = OrderRequest(
        client_order_id=client_id,
        product_id=asset.product_id,
        side=side,
        portfolio_uuid=portfolio_uuid,
        base_size=verdict.quantity,
        quote_size=(verdict.quantity * price) if side == BUY else None,
    )
    outcome = submit_live_order(db, exchange, settings, request)
    order = db.scalar(select(Order).where(Order.client_order_id == client_id))
    if order is not None:
        order.strategy_key = strategy_key
        order.reason = reason
    if outcome["preview_rejected"]:
        signal = _record_signal(db, asset.product_id, strategy_key, side, "The venue preview rejected the order.", False, now, "live")
        return {"signal": signal, "fill": None}
    if order is None or _trade_exists(db, order.id) or outcome["filled_quantity"] <= 0:
        signal = _record_signal(db, asset.product_id, strategy_key, side, reason, True, now, "live")
        return {"signal": signal, "fill": None}
    fill_price_value = outcome["average_price"] or price
    fee = outcome["filled_quantity"] * fill_price_value * fee_rate
    order.fee = fee
    db.add(
        Trade(
            order_id=order.id,
            exchange_trade_id=outcome["order_id"],
            product_id=asset.product_id,
            side=side,
            quantity=outcome["filled_quantity"],
            price=fill_price_value,
            fee=fee,
            realized_pnl=_ZERO,
            strategy_key=strategy_key,
            reason=reason,
            mode="live",
            executed_at=now,
        )
    )
    _update_live_position(db, asset, strategy_key, side, outcome["filled_quantity"], fill_price_value, limits, now)
    signal = _record_signal(db, asset.product_id, strategy_key, side, reason, True, now, "live")
    return {
        "signal": signal,
        "fill": {
            "client_order_id": client_id,
            "product_id": asset.product_id,
            "side": side,
            "quantity": money_str(outcome["filled_quantity"]),
            "price": money_str(fill_price_value),
        },
    }


def _live_protection(db, exchange, settings, portfolio_uuid, asset, snap, fee_rate, limits, book, base_qty, quote_qty, signals, fills, now) -> None:
    if snap is None or snap.price is None:
        return
    positions = list(
        db.scalars(
            select(Position).where(Position.mode == "live", Position.status == "open", Position.product_id == asset.product_id)
        ).all()
    )
    for position in positions:
        kind = None
        reason = None
        if position.stop_loss_price is not None and snap.price <= position.stop_loss_price:
            kind, reason = "stop", "Mark reached the stop-loss instruction."
        elif position.take_profit_price is not None and snap.price >= position.take_profit_price:
            kind, reason = "take", "Mark reached the take-profit instruction."
        if kind is None or reason is None:
            continue
        outcome = _attempt(
            db,
            exchange,
            settings,
            portfolio_uuid,
            asset,
            snap,
            position.strategy_key,
            SELL,
            reason,
            kind,
            True,
            fee_rate,
            limits,
            book,
            base_qty,
            quote_qty,
            ensure_utc(position.opened_at),
            now,
            position.quantity,
        )
        signals.append(outcome["signal"])
        if outcome["fill"] is not None:
            fills.append(outcome["fill"])


def _update_live_position(db, asset, strategy_key, side, quantity, price, limits, now) -> None:
    position = _live_position(db, asset.product_id, strategy_key)
    if side == BUY:
        if position is None:
            db.add(
                Position(
                    product_id=asset.product_id,
                    asset_symbol=asset.symbol,
                    quantity=quantity,
                    entry_price=price,
                    stop_loss_price=price * (Decimal("1") - limits.stop_loss_pct / _HUNDRED),
                    take_profit_price=price * (Decimal("1") + limits.take_profit_pct / _HUNDRED),
                    strategy_key=strategy_key,
                    status="open",
                    mode="live",
                    opened_at=now,
                    closed_at=None,
                )
            )
            return
        total = position.quantity + quantity
        position.entry_price = (position.quantity * position.entry_price + quantity * price) / total
        position.quantity = total
        position.stop_loss_price = position.entry_price * (Decimal("1") - limits.stop_loss_pct / _HUNDRED)
        position.take_profit_price = position.entry_price * (Decimal("1") + limits.take_profit_pct / _HUNDRED)
        return
    if position is None:
        return
    position.quantity -= quantity
    if position.quantity <= 0:
        position.quantity = _ZERO
        position.status = "closed"
        position.closed_at = now


def _live_position(db, product_id: str, strategy_key: str) -> Position | None:
    return db.scalar(
        select(Position).where(
            Position.mode == "live",
            Position.status == "open",
            Position.product_id == product_id,
            Position.strategy_key == strategy_key,
        )
    )


def _trade_exists(db, order_id: int) -> bool:
    return db.scalar(select(Trade.id).where(Trade.order_id == order_id)) is not None


def _qty(lines, asset: str) -> Decimal:
    return sum((line.total for line in lines if line.asset == asset), _ZERO)


def _live_client_id(strategy: str, product: str, stamp: datetime, side: str, kind: str) -> str:
    raw = f"live-{strategy}-{product}-{int(ensure_utc(stamp).timestamp())}-{side[:1]}-{kind}"
    if len(raw) <= 64:
        return raw
    digest = hashlib.sha256(raw.encode()).hexdigest()[:16]
    return f"live-{int(ensure_utc(stamp).timestamp())}-{digest}"


def _attach(order: Order, remote) -> None:
    order.exchange_order_id = remote.order_id or order.exchange_order_id
    order.status = remote.status or order.status
    if remote.filled_size is not None:
        order.filled_quantity = remote.filled_size
    elif order.requested_quantity is not None:
        order.filled_quantity = order.requested_quantity
    if remote.average_filled_price is not None:
        order.average_fill_price = remote.average_filled_price
    order.updated_at = utcnow()


def _outcome(order: Order, *, placed: bool, adopted: bool, preview_rejected: bool) -> dict:
    return {
        "placed": placed,
        "adopted": adopted,
        "preview_rejected": preview_rejected,
        "local_order_id": order.id,
        "order_id": order.exchange_order_id,
        "status": order.status,
        "filled_quantity": order.filled_quantity,
        "average_price": order.average_fill_price,
    }


def paper_quantity(db: Session, asset: str) -> Decimal:
    row = db.get(PaperBalance, asset)
    return row.quantity if row is not None else _ZERO

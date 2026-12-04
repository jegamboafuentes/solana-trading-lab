"""Risk checks for a paper order. A rejection is a normal result."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from app.domain.paper import floor_to_increment

_HUNDRED = Decimal("100")
_ZERO = Decimal("0")


@dataclass(frozen=True)
class RiskLimits:
    emergency_stop: bool
    block_new_entries: bool
    max_position_allocation_pct: Decimal
    max_capital_allocation_pct: Decimal
    max_open_positions: int
    max_daily_loss_pct: Decimal
    max_drawdown_pct: Decimal
    cooldown_seconds: int
    max_spread_bps: Decimal
    stop_loss_pct: Decimal
    take_profit_pct: Decimal
    entry_block_reason: str = "books_unreconciled"


@dataclass(frozen=True)
class OrderIntent:
    side: str
    requested_quantity: Decimal
    price: Decimal
    fee_rate: Decimal
    is_exit: bool
    opens_new_position: bool
    duplicate: bool
    spread_bps: Decimal | None
    base_available: Decimal
    quote_available: Decimal
    base_increment: Decimal | None
    base_min_size: Decimal | None
    quote_min_size: Decimal | None
    existing_position_notional: Decimal
    invested_notional: Decimal
    equity: Decimal
    peak_equity: Decimal
    day_start_equity: Decimal
    open_positions: int
    last_order_at: datetime | None
    now: datetime


@dataclass(frozen=True)
class RiskVerdict:
    allowed: bool
    reason: str
    quantity: Decimal


def review_order(intent: OrderIntent, limits: RiskLimits) -> RiskVerdict:
    if intent.duplicate:
        return _reject("duplicate_client_order_id")
    if limits.emergency_stop:
        return _reject("emergency_stop")
    if not intent.is_exit:
        blocked = _entry_block(intent, limits)
        if blocked is not None:
            return blocked
    quantity, sized_reason = _size(intent, limits)
    if quantity <= 0:
        return _reject(sized_reason or ("insufficient_quote" if intent.side == "BUY" else "insufficient_base"))
    if _below_minimum(intent, quantity):
        return _reject("below_minimum")
    if quantity < intent.requested_quantity:
        return RiskVerdict(True, "partial_fill", quantity)
    return RiskVerdict(True, "accepted", quantity)


def _entry_block(intent: OrderIntent, limits: RiskLimits) -> RiskVerdict | None:
    if limits.block_new_entries:
        return _reject(limits.entry_block_reason)
    if intent.last_order_at is not None:
        elapsed = intent.now - intent.last_order_at
        if elapsed < timedelta(seconds=limits.cooldown_seconds):
            return _reject("cooldown")
    if _loss_pct(intent.day_start_equity, intent.equity) >= limits.max_daily_loss_pct:
        return _reject("daily_loss")
    if _loss_pct(intent.peak_equity, intent.equity) >= limits.max_drawdown_pct:
        return _reject("drawdown")
    if intent.spread_bps is None or intent.spread_bps > limits.max_spread_bps:
        return _reject("wide_spread")
    if intent.opens_new_position and intent.open_positions >= limits.max_open_positions:
        return _reject("max_open_positions")
    return None


def _size(intent: OrderIntent, limits: RiskLimits) -> tuple[Decimal, str | None]:
    quantity = intent.requested_quantity
    reason = None
    if intent.side == "BUY":
        unit = intent.price * (Decimal("1") + intent.fee_rate)
        if unit <= 0:
            return _ZERO, "insufficient_quote"
        affordable = intent.quote_available / unit
        if affordable < quantity:
            quantity = affordable
            reason = "insufficient_quote"
        if quantity <= 0:
            return _ZERO, reason or "insufficient_quote"
        position_room = intent.equity * limits.max_position_allocation_pct / _HUNDRED - intent.existing_position_notional
        if position_room <= 0:
            return _ZERO, "position_allocation"
        position_qty = position_room / intent.price
        if position_qty < quantity:
            quantity = position_qty
            reason = "position_allocation"
        capital_room = intent.equity * limits.max_capital_allocation_pct / _HUNDRED - intent.invested_notional
        if capital_room <= 0:
            return _ZERO, "capital_allocation"
        capital_qty = capital_room / intent.price
        if capital_qty < quantity:
            quantity = capital_qty
            reason = "capital_allocation"
    else:
        if intent.base_available < quantity:
            quantity = intent.base_available
            reason = "insufficient_base"
    quantity = floor_to_increment(quantity, intent.base_increment)
    return quantity, reason


def _below_minimum(intent: OrderIntent, quantity: Decimal) -> bool:
    if intent.base_min_size is not None and quantity < intent.base_min_size:
        return True
    notional = intent.price * quantity
    return intent.quote_min_size is not None and notional < intent.quote_min_size


def _loss_pct(start: Decimal, current: Decimal) -> Decimal:
    if start <= 0 or current >= start:
        return _ZERO
    return (start - current) / start * _HUNDRED


def _reject(reason: str) -> RiskVerdict:
    return RiskVerdict(False, reason, _ZERO)

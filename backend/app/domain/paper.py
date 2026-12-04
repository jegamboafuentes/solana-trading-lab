"""Paper fill prices. The exchange is not asked to trade."""

from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

from app.domain.constants import PAPER_SLIPPAGE_BPS

_BPS = Decimal("10000")
_ONE = Decimal("1")
_ZERO = Decimal("0")


@dataclass(frozen=True)
class PaperFill:
    quantity: Decimal
    price: Decimal
    notional: Decimal
    fee: Decimal
    quote_delta: Decimal
    base_delta: Decimal
    realized_pnl: Decimal


def floor_to_increment(value: Decimal, increment: Decimal | None) -> Decimal:
    if value <= 0:
        return _ZERO
    if increment is None or increment <= 0:
        return value
    steps = (value / increment).to_integral_value(rounding=ROUND_DOWN)
    return steps * increment


def fill_price(
    side: str,
    *,
    bid: Decimal | None,
    ask: Decimal | None,
    mid: Decimal | None,
    slippage_bps: Decimal = PAPER_SLIPPAGE_BPS,
) -> Decimal | None:
    """Buy at the ask plus slippage. Sell at the bid minus slippage."""

    slip = slippage_bps / _BPS
    if side == "BUY":
        touch = ask if ask is not None else mid
        if touch is None:
            return None
        return touch * (_ONE + slip)
    touch = bid if bid is not None else mid
    if touch is None:
        return None
    return touch * (_ONE - slip)


def settle_fill(
    side: str,
    quantity: Decimal,
    price: Decimal,
    fee_rate: Decimal,
    average_entry: Decimal | None,
) -> PaperFill:
    notional = price * quantity
    fee = notional * fee_rate
    if side == "BUY":
        realized = _ZERO
        quote_delta = -(notional + fee)
        base_delta = quantity
    else:
        entry_pnl = _ZERO if average_entry is None else (price - average_entry) * quantity
        realized = entry_pnl - fee
        quote_delta = notional - fee
        base_delta = -quantity
    return PaperFill(
        quantity=quantity,
        price=price,
        notional=notional,
        fee=fee,
        quote_delta=quote_delta,
        base_delta=base_delta,
        realized_pnl=realized,
    )

"""Pure portfolio math used by the paper book and the exchange snapshot."""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Holding:
    asset: str
    quantity: Decimal
    is_cash: bool
    average_entry_price: Decimal | None = None
    available: Decimal | None = None
    hold: Decimal | None = None


@dataclass(frozen=True)
class ValuedLine:
    asset: str
    quantity: Decimal
    available: Decimal | None
    hold: Decimal | None
    is_cash: bool
    price: Decimal | None
    market_value: Decimal | None
    average_entry_price: Decimal | None


@dataclass(frozen=True)
class ValuedBook:
    total: Decimal | None
    cash: Decimal
    invested: Decimal | None
    unrealized: Decimal | None
    usdc_peg_assumed: bool
    lines: tuple[ValuedLine, ...]


def net_return_pct(total: Decimal, starting: Decimal) -> Decimal | None:
    if starting == 0:
        return None
    return (total - starting) / starting * Decimal("100")


def max_drawdown_ratio(values: list[Decimal]) -> Decimal | None:
    """Peak-to-trough drop as a fraction of the peak. None when history is empty."""
    if not values:
        return None
    peak = values[0]
    worst = Decimal("0")
    for value in values:
        if value > peak:
            peak = value
        if peak > 0:
            drop = (peak - value) / peak
            if drop > worst:
                worst = drop
    return worst


def value_holdings(holdings: list[Holding] | tuple[Holding, ...], prices: dict[str, Decimal]) -> ValuedBook:
    """Mark holdings in USD.

    USD is cash at 1. USDC is cash at its USD price, or at 1 when that price
    is missing. The peg is reported. Any other asset without a price leaves
    the book total unknown instead of inventing a value.
    """
    cash = Decimal("0")
    invested = Decimal("0")
    unrealized = Decimal("0")
    missing = False
    usdc_peg = False
    lines: list[ValuedLine] = []
    for holding in holdings:
        price, peg = _price_for(holding, prices)
        if peg:
            usdc_peg = True
        market = None if price is None else holding.quantity * price
        if holding.is_cash or holding.asset in {"USD", "USDC"}:
            if market is not None:
                cash += market
        elif price is None:
            missing = True
        else:
            invested += market or Decimal("0")
            entry = holding.average_entry_price
            if entry is not None:
                unrealized += (price - entry) * holding.quantity
        lines.append(
            ValuedLine(
                asset=holding.asset,
                quantity=holding.quantity,
                available=holding.available,
                hold=holding.hold,
                is_cash=holding.is_cash or holding.asset in {"USD", "USDC"},
                price=price,
                market_value=market,
                average_entry_price=holding.average_entry_price,
            )
        )
    return ValuedBook(
        total=None if missing else cash + invested,
        cash=cash,
        invested=None if missing else invested,
        unrealized=None if missing else unrealized,
        usdc_peg_assumed=usdc_peg,
        lines=tuple(lines),
    )


def _price_for(holding: Holding, prices: dict[str, Decimal]) -> tuple[Decimal | None, bool]:
    if holding.asset == "USD":
        return Decimal("1"), False
    if holding.asset == "USDC":
        if "USDC" in prices:
            return prices["USDC"], False
        return Decimal("1"), holding.quantity != 0
    return prices.get(holding.asset), False

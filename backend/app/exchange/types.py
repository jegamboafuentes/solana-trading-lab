"""Exchange-neutral types returned by every venue adapter."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True)
class KeyPermissions:
    can_view: bool
    can_trade: bool
    can_transfer: bool
    portfolio_uuid: str | None
    portfolio_type: str | None


@dataclass(frozen=True)
class PortfolioRef:
    uuid: str
    name: str
    portfolio_type: str
    deleted: bool


@dataclass(frozen=True)
class BalanceLine:
    asset: str
    total: Decimal
    available: Decimal
    hold: Decimal
    is_cash: bool
    account_uuid: str | None = None
    average_entry_price: Decimal | None = None
    # True when this quantity was parsed from a JSON number rather than a string.
    quantity_from_float: bool = False


@dataclass(frozen=True)
class PortfolioBreakdown:
    portfolio: PortfolioRef
    balances: tuple[BalanceLine, ...]
    reported_total_value: Decimal | None
    reported_total_currency: str | None
    used_float_fields: bool


@dataclass(frozen=True)
class Product:
    product_id: str
    base_currency: str
    quote_currency: str
    base_name: str
    price: Decimal | None
    price_change_24h_pct: Decimal | None
    volume_24h: Decimal | None
    status: str
    product_type: str
    trading_disabled: bool
    is_disabled: bool
    cancel_only: bool
    view_only: bool
    limit_only: bool
    auction_mode: bool
    base_increment: Decimal | None
    quote_increment: Decimal | None
    base_min_size: Decimal | None
    quote_min_size: Decimal | None


@dataclass(frozen=True)
class Candle:
    start: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


@dataclass(frozen=True)
class OrderBookLevel:
    price: Decimal
    size: Decimal


@dataclass(frozen=True)
class OrderBook:
    product_id: str
    bids: tuple[OrderBookLevel, ...]
    asks: tuple[OrderBookLevel, ...]
    time: datetime | None
    spread_bps: Decimal | None
    spread_absolute: Decimal | None


@dataclass(frozen=True)
class FeeSummary:
    taker_fee_rate: Decimal | None
    maker_fee_rate: Decimal | None
    pricing_tier: str | None
    is_mock: bool
    note: str


@dataclass(frozen=True)
class ExchangeOrder:
    order_id: str
    product_id: str
    side: str
    status: str
    client_order_id: str | None
    filled_size: Decimal | None
    average_filled_price: Decimal | None


@dataclass(frozen=True)
class Fill:
    entry_id: str
    trade_id: str
    order_id: str
    product_id: str
    side: str
    price: Decimal
    size: Decimal
    commission: Decimal
    liquidity_indicator: str
    trade_time: datetime


@dataclass(frozen=True)
class Page:
    items: tuple
    cursor: str | None
    has_next: bool


@dataclass(frozen=True)
class OrderRequest:
    client_order_id: str
    product_id: str
    side: str
    portfolio_uuid: str
    base_size: Decimal | None = None
    quote_size: Decimal | None = None


@dataclass(frozen=True)
class OrderPreview:
    accepted: bool
    base_size: Decimal | None
    quote_size: Decimal | None
    commission: Decimal | None
    errors: tuple[str, ...]

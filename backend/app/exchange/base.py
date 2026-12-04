"""Venue contract.

Reads are always available. Preview, placement, and cancel exist for the live
path and stay unreachable until that path is explicitly armed.
"""

from typing import Protocol

from app.exchange.types import (
    Candle,
    FeeSummary,
    Fill,
    KeyPermissions,
    OrderBook,
    OrderPreview,
    OrderRequest,
    Page,
    PortfolioBreakdown,
    PortfolioRef,
    Product,
    BalanceLine,
    ExchangeOrder,
)


class Exchange(Protocol):
    name: str
    is_mock: bool

    def get_key_permissions(self) -> KeyPermissions: ...

    def list_portfolios(self) -> tuple[PortfolioRef, ...]: ...

    def get_portfolio_breakdown(self, portfolio_uuid: str) -> PortfolioBreakdown: ...

    def list_accounts(self, portfolio_uuid: str) -> tuple[BalanceLine, ...]: ...

    def list_spot_products(self) -> tuple[Product, ...]: ...

    def get_product(self, product_id: str) -> Product: ...

    def get_candles(self, product_id: str, start: str, end: str, granularity: str, limit: int) -> tuple[Candle, ...]: ...

    def get_product_book(self, product_id: str, limit: int = 10) -> OrderBook: ...

    def get_fee_summary(self) -> FeeSummary: ...

    def list_orders(self, portfolio_uuid: str, limit: int = 50, cursor: str | None = None) -> Page: ...

    def list_fills(self, portfolio_uuid: str, limit: int = 50, cursor: str | None = None) -> Page: ...

    def find_order_by_client_id(self, portfolio_uuid: str, client_order_id: str) -> ExchangeOrder | None: ...

    def preview_market_order(self, request: OrderRequest) -> OrderPreview: ...

    def place_market_order(self, request: OrderRequest) -> ExchangeOrder: ...

    def cancel_orders(self, order_ids: tuple[str, ...]) -> tuple[str, ...]: ...

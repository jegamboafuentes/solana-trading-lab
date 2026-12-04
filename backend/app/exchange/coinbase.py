"""Coinbase Advanced Trade reads.

Endpoints, in official SDK names:

- get_api_key_permissions
- get_portfolios
- get_portfolio_breakdown
- get_accounts(retail_portfolio_id=...)
- get_products(product_type=SPOT, get_all_products=True, get_tradability_status=True)
- get_product
- get_candles
- get_product_book
- get_best_bid_ask
- get_transaction_summary
- list_orders(retail_portfolio_id=...)
- get_fills(retail_portfolio_id=...)

Preview, market placement, and cancel call the official SDK only when this
process was constructed with order submission enabled. The factory leaves
that flag off. This module does not call fund movement.
"""

from decimal import Decimal
from typing import Any

from app.domain.money import to_decimal
from app.exchange.errors import ExchangeError, ExchangeNotFound, ExchangeRateLimited
from app.exchange.parsing import (
    as_mapping,
    parse_account,
    parse_breakdown,
    parse_candle,
    parse_fee_summary,
    parse_fill,
    parse_cancelled_ids,
    parse_created_order,
    parse_order,
    parse_order_book,
    parse_preview,
    parse_permissions,
    parse_portfolio_ref,
    parse_product,
)
from app.exchange.types import (
    BalanceLine,
    Candle,
    FeeSummary,
    KeyPermissions,
    ExchangeOrder,
    OrderBook,
    OrderPreview,
    OrderRequest,
    Page,
    PortfolioBreakdown,
    PortfolioRef,
    Product,
)


class CoinbaseReadOnlyExchange:
    name = "coinbase_advanced_trade"
    is_mock = False

    def __init__(self, client: Any, *, orders_enabled: bool = False) -> None:
        self._client = client
        self.orders_enabled = orders_enabled

    def get_key_permissions(self) -> KeyPermissions:
        return parse_permissions(self._call(self._client.get_api_key_permissions))

    def list_portfolios(self) -> tuple[PortfolioRef, ...]:
        data = self._call(self._client.get_portfolios)
        return tuple(parse_portfolio_ref(item) for item in data.get("portfolios") or [])

    def get_portfolio_breakdown(self, portfolio_uuid: str) -> PortfolioBreakdown:
        data = self._call(self._client.get_portfolio_breakdown, portfolio_uuid, currency="USD")
        return parse_breakdown(data)

    def list_accounts(self, portfolio_uuid: str) -> tuple[BalanceLine, ...]:
        lines: list[BalanceLine] = []
        cursor: str | None = None
        for _ in range(20):
            data = self._call(self._client.get_accounts, limit=250, cursor=cursor, retail_portfolio_id=portfolio_uuid)
            lines.extend(parse_account(item) for item in data.get("accounts") or [])
            next_cursor = data.get("cursor") or None
            if not data.get("has_next") or not next_cursor or next_cursor == cursor:
                break
            cursor = next_cursor
        return tuple(line for line in lines if line.asset)

    def list_spot_products(self) -> tuple[Product, ...]:
        data = self._call(
            self._client.get_products,
            product_type="SPOT",
            get_all_products=True,
            get_tradability_status=True,
            limit=250,
        )
        return tuple(parse_product(item) for item in data.get("products") or [])

    def get_product(self, product_id: str) -> Product:
        data = self._call(self._client.get_product, product_id, get_tradability_status=True)
        product = data.get("product") if isinstance(data.get("product"), dict) else data
        parsed = parse_product(product)
        if not parsed.product_id:
            raise ExchangeNotFound(f"unknown product {product_id}")
        return parsed

    def get_candles(self, product_id: str, start: str, end: str, granularity: str, limit: int) -> tuple[Candle, ...]:
        data = self._call(
            self._client.get_candles,
            product_id,
            start,
            end,
            granularity,
            limit=limit,
        )
        return tuple(parse_candle(item) for item in data.get("candles") or [])

    def get_product_book(self, product_id: str, limit: int = 10) -> OrderBook:
        data = self._call(self._client.get_product_book, product_id, limit=limit)
        book = parse_order_book(data)
        if book.spread_absolute is None or book.spread_bps is None:
            best = self._call(self._client.get_best_bid_ask, product_ids=[product_id])
            return _merge_spread(book, best)
        return book

    def get_fee_summary(self) -> FeeSummary:
        return parse_fee_summary(self._call(self._client.get_transaction_summary, product_type="SPOT"))

    def list_orders(self, portfolio_uuid: str, limit: int = 50, cursor: str | None = None) -> Page:
        data = self._call(
            self._client.list_orders,
            limit=limit,
            cursor=cursor,
            retail_portfolio_id=portfolio_uuid,
            product_type="SPOT",
        )
        items = tuple(parse_order(item) for item in data.get("orders") or [])
        return Page(items=items, cursor=data.get("cursor") or None, has_next=bool(data.get("has_next")))

    def list_fills(self, portfolio_uuid: str, limit: int = 50, cursor: str | None = None) -> Page:
        data = self._call(
            self._client.get_fills,
            limit=limit,
            cursor=cursor,
            retail_portfolio_id=portfolio_uuid,
            product_types=["SPOT"],
        )
        items = tuple(parse_fill(item) for item in data.get("fills") or [])
        return Page(items=items, cursor=data.get("cursor") or None, has_next=bool(data.get("has_next")))

    def find_order_by_client_id(self, portfolio_uuid: str, client_order_id: str) -> ExchangeOrder | None:
        cursor: str | None = None
        for _ in range(3):
            page = self.list_orders(portfolio_uuid, limit=100, cursor=cursor)
            for item in page.items:
                if item.client_order_id == client_order_id:
                    return item
            if not page.has_next or not page.cursor or page.cursor == cursor:
                return None
            cursor = page.cursor
        return None

    def preview_market_order(self, request: OrderRequest) -> OrderPreview:
        self._require_submission()
        data = self._call(
            self._client.preview_market_order,
            product_id=request.product_id,
            side=request.side,
            retail_portfolio_id=request.portfolio_uuid,
            **_market_kwargs(request),
        )
        return parse_preview(data)

    def place_market_order(self, request: OrderRequest) -> ExchangeOrder:
        self._require_submission()
        size = _market_kwargs(request)
        if request.side == "BUY":
            method = self._client.market_order_buy
        elif request.side == "SELL":
            method = self._client.market_order_sell
        else:
            raise ExchangeError("Order side must be BUY or SELL")
        try:
            data = self._call(
                method,
                request.client_order_id,
                request.product_id,
                retail_portfolio_id=request.portfolio_uuid,
                **{key: value for key, value in size.items() if key in {"quote_size", "base_size"}},
            )
            return parse_created_order(data)
        except ValueError as exc:
            raise ExchangeError("Coinbase rejected the order") from exc

    def cancel_orders(self, order_ids: tuple[str, ...]) -> tuple[str, ...]:
        self._require_submission()
        if not order_ids:
            return ()
        data = self._call(self._client.cancel_orders, list(order_ids))
        return parse_cancelled_ids(data)

    def _require_submission(self) -> None:
        if not self.orders_enabled:
            raise ExchangeError("Live order submission is disabled on this process")

    def _call(self, method: Any, *args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            raw = method(*args, **kwargs)
        except ExchangeError:
            raise
        except Exception as exc:
            status = _status_code(exc)
            if status == 404:
                raise ExchangeNotFound("Coinbase resource was not found") from exc
            if status == 429:
                raise ExchangeRateLimited("Coinbase rate limit exceeded") from exc
            raise ExchangeError(f"Coinbase read failed with status {status}") from exc
        return as_mapping(raw)


def _size(value: Decimal | None) -> str:
    if value is None:
        raise ExchangeError("Order size is missing")
    return format(value, "f")


def _market_kwargs(request: OrderRequest) -> dict[str, str]:
    if request.side == "BUY":
        return {"quote_size": _size(request.quote_size)}
    if request.side == "SELL":
        return {"base_size": _size(request.base_size)}
    raise ExchangeError("Order side must be BUY or SELL")


def _status_code(exc: Exception) -> int | None:
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if isinstance(status, int):
        return status
    return None


def _merge_spread(book: OrderBook, raw: Any) -> OrderBook:
    data = as_mapping(raw)
    pricebooks = data.get("pricebooks") or []
    if not pricebooks:
        return book
    first = as_mapping(pricebooks[0])
    bids = first.get("bids") or []
    asks = first.get("asks") or []
    bid = as_mapping(bids[0]).get("price") if bids else None
    ask = as_mapping(asks[0]).get("price") if asks else None
    bid_dec = to_decimal(bid)
    ask_dec = to_decimal(ask)
    spread = ask_dec - bid_dec if bid_dec is not None and ask_dec is not None else None
    bps = None
    if spread is not None and bid_dec is not None and ask_dec is not None:
        mid = (ask_dec + bid_dec) / 2
        if mid != 0:
            bps = spread / mid * Decimal("10000")
    return OrderBook(
        product_id=book.product_id or str(first.get("product_id") or ""),
        bids=book.bids,
        asks=book.asks,
        time=book.time,
        spread_bps=bps,
        spread_absolute=spread,
    )

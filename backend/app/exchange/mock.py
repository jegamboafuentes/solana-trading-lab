"""Deterministic mock venue.

ORCA-USD is listed and disabled. DRIFT is omitted. Both cases are fixtures,
not statements about Coinbase's live catalog. Prices are constant decimals.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.domain.constants import GRANULARITY_SECONDS, MOCK_SOL_USD
from app.domain.time import utcnow
from app.exchange.errors import ExchangeError, ExchangeNotFound
from app.exchange.types import (
    BalanceLine,
    Candle,
    ExchangeOrder,
    FeeSummary,
    Fill,
    KeyPermissions,
    OrderBook,
    OrderBookLevel,
    OrderPreview,
    OrderRequest,
    Page,
    PortfolioBreakdown,
    PortfolioRef,
    Product,
)

EXPERIMENTAL_PORTFOLIO = "11111111-1111-4111-8111-111111111111"
OTHER_PORTFOLIO = "22222222-2222-4222-8222-222222222222"

_MOCK_PRICES: dict[str, tuple[Decimal, Decimal, Decimal]] = {
    # symbol, price, 24h change percent, volume
    "SOL": (MOCK_SOL_USD, Decimal("1.25"), Decimal("1800000")),
    "BONK": (Decimal("0.00002150"), Decimal("4.20"), Decimal("900000")),
    "WIF": (Decimal("1.85"), Decimal("-2.10"), Decimal("450000")),
    "JUP": (Decimal("0.92"), Decimal("0.40"), Decimal("320000")),
    "JTO": (Decimal("2.40"), Decimal("3.10"), Decimal("210000")),
    "PYTH": (Decimal("0.35"), Decimal("-0.80"), Decimal("150000")),
    "RAY": (Decimal("1.70"), Decimal("1.10"), Decimal("125000")),
    "ORCA": (Decimal("2.15"), Decimal("0.20"), Decimal("80000")),
    "KMNO": (Decimal("0.08"), Decimal("6.50"), Decimal("60000")),
    "POPCAT": (Decimal("0.42"), Decimal("-3.40"), Decimal("275000")),
}


def _product(symbol: str, *, trading_disabled: bool = False) -> Product:
    price, change, volume = _MOCK_PRICES[symbol]
    return Product(
        product_id=f"{symbol}-USD",
        base_currency=symbol,
        quote_currency="USD",
        base_name=symbol,
        price=price,
        price_change_24h_pct=change,
        volume_24h=volume,
        status="online",
        product_type="SPOT",
        trading_disabled=trading_disabled,
        is_disabled=False,
        cancel_only=False,
        view_only=False,
        limit_only=False,
        auction_mode=False,
        base_increment=Decimal("0.00000001"),
        quote_increment=Decimal("0.01") if price >= 1 else Decimal("0.00000001"),
        base_min_size=Decimal("0.00000001"),
        quote_min_size=Decimal("1"),
    )


class MockExchange:
    name = "mock"
    is_mock = True

    def __init__(self) -> None:
        self._products = {product.product_id: product for product in self._build_products()}
        self._orders: dict[str, ExchangeOrder] = {}
        self.preview_calls = 0
        self.place_calls = 0
        self.cancel_calls = 0
        self.preview_errors: tuple[str, ...] = ()
        self._portfolios = {
            EXPERIMENTAL_PORTFOLIO: (
                "Experimental SOL",
                "DEFAULT",
                (
                    BalanceLine("SOL", Decimal("0.777"), Decimal("0.777"), Decimal("0"), False),
                    BalanceLine("USD", Decimal("0"), Decimal("0"), Decimal("0"), True),
                ),
            ),
            OTHER_PORTFOLIO: (
                "Other funds",
                "CONSUMER",
                (BalanceLine("USDC", Decimal("25"), Decimal("25"), Decimal("0"), True),),
            ),
        }

    @staticmethod
    def _build_products() -> tuple[Product, ...]:
        products = [_product(symbol) for symbol in _MOCK_PRICES if symbol != "ORCA"]
        products.append(_product("ORCA", trading_disabled=True))
        return tuple(products)

    def get_key_permissions(self) -> KeyPermissions:
        return KeyPermissions(
            can_view=True,
            can_trade=False,
            can_transfer=False,
            portfolio_uuid=None,
            portfolio_type="DEFAULT",
        )

    def list_portfolios(self) -> tuple[PortfolioRef, ...]:
        return tuple(
            PortfolioRef(uuid=uuid, name=name, portfolio_type=kind, deleted=False)
            for uuid, (name, kind, _balances) in self._portfolios.items()
        )

    def get_portfolio_breakdown(self, portfolio_uuid: str) -> PortfolioBreakdown:
        name, kind, balances = self._require(portfolio_uuid)
        reported = None
        if portfolio_uuid == EXPERIMENTAL_PORTFOLIO:
            reported = Decimal("0.777") * MOCK_SOL_USD
        elif portfolio_uuid == OTHER_PORTFOLIO:
            reported = Decimal("25")
        return PortfolioBreakdown(
            portfolio=PortfolioRef(uuid=portfolio_uuid, name=name, portfolio_type=kind, deleted=False),
            balances=balances,
            reported_total_value=reported,
            reported_total_currency="USD",
            used_float_fields=False,
        )

    def list_accounts(self, portfolio_uuid: str) -> tuple[BalanceLine, ...]:
        _name, _kind, balances = self._require(portfolio_uuid)
        return balances

    def list_spot_products(self) -> tuple[Product, ...]:
        return tuple(self._products.values())

    def get_product(self, product_id: str) -> Product:
        product = self._products.get(product_id)
        if product is None:
            raise ExchangeNotFound(f"unknown product {product_id}")
        return product

    def get_candles(self, product_id: str, start: str, end: str, granularity: str, limit: int) -> tuple[Candle, ...]:
        product = self.get_product(product_id)
        del start
        end_dt = datetime.fromtimestamp(int(end), tz=timezone.utc) if end else utcnow()
        step = timedelta(seconds=GRANULARITY_SECONDS[granularity])
        price = product.price or Decimal("0")
        candles: list[Candle] = []
        cursor = end_dt - step
        for index in range(limit):
            delta = Decimal(index % 5) * Decimal("0.01")
            close = price + delta
            candles.append(
                Candle(
                    start=cursor,
                    open=close - Decimal("0.01"),
                    high=close + Decimal("0.02"),
                    low=close - Decimal("0.02"),
                    close=close,
                    volume=Decimal("1000") + Decimal(index),
                )
            )
            cursor = cursor - step
        return tuple(candles)

    def get_product_book(self, product_id: str, limit: int = 10) -> OrderBook:
        product = self.get_product(product_id)
        price = product.price or Decimal("0")
        half = price * Decimal("0.00025")
        bid = price - half
        ask = price + half
        return OrderBook(
            product_id=product_id,
            bids=tuple(OrderBookLevel(bid, Decimal("10")) for _ in range(min(limit, 1))),
            asks=tuple(OrderBookLevel(ask, Decimal("10")) for _ in range(min(limit, 1))),
            time=utcnow(),
            spread_bps=Decimal("5"),
            spread_absolute=ask - bid,
        )

    def get_fee_summary(self) -> FeeSummary:
        return FeeSummary(
            taker_fee_rate=Decimal("0.006"),
            maker_fee_rate=Decimal("0.004"),
            pricing_tier="MOCK",
            is_mock=True,
            note="Illustrative mock fees. Live fees come from Coinbase Get Transaction Summary.",
        )

    def list_orders(self, portfolio_uuid: str, limit: int = 50, cursor: str | None = None) -> Page:
        self._require(portfolio_uuid)
        del cursor
        items = tuple(self._orders.values())[:limit]
        return Page(items=items, cursor=None, has_next=False)

    def find_order_by_client_id(self, portfolio_uuid: str, client_order_id: str) -> ExchangeOrder | None:
        self._require(portfolio_uuid)
        return self._orders.get(client_order_id)

    def preview_market_order(self, request: OrderRequest) -> OrderPreview:
        self._require(request.portfolio_uuid)
        self.preview_calls += 1
        if self.preview_errors:
            return OrderPreview(False, None, None, None, self.preview_errors)
        return OrderPreview(True, request.base_size, request.quote_size, Decimal("0.01"), ())

    def place_market_order(self, request: OrderRequest) -> ExchangeOrder:
        self._require(request.portfolio_uuid)
        self.place_calls += 1
        if request.side not in {"BUY", "SELL"}:
            raise ExchangeError("Order side must be BUY or SELL")
        order = ExchangeOrder(
            order_id=f"mock-{len(self._orders) + 1}",
            product_id=request.product_id,
            side=request.side,
            status="FILLED",
            client_order_id=request.client_order_id,
            filled_size=request.base_size or Decimal("0.01"),
            average_filled_price=Decimal("70.37"),
        )
        self._orders[request.client_order_id] = order
        return order

    def cancel_orders(self, order_ids: tuple[str, ...]) -> tuple[str, ...]:
        self.cancel_calls += 1
        cancelled: list[str] = []
        for client_id, order in list(self._orders.items()):
            if order.order_id in order_ids and order.status != "CANCELLED":
                self._orders[client_id] = ExchangeOrder(
                    order_id=order.order_id,
                    product_id=order.product_id,
                    side=order.side,
                    status="CANCELLED",
                    client_order_id=order.client_order_id,
                    filled_size=order.filled_size,
                    average_filled_price=order.average_filled_price,
                )
                cancelled.append(order.order_id)
        return tuple(cancelled)

    def list_fills(self, portfolio_uuid: str, limit: int = 50, cursor: str | None = None) -> Page:
        self._require(portfolio_uuid)
        del limit, cursor
        empty: tuple[Fill, ...] = ()
        return Page(items=empty, cursor=None, has_next=False)

    def _require(self, portfolio_uuid: str):
        found = self._portfolios.get(portfolio_uuid)
        if found is None:
            raise ExchangeNotFound("unknown portfolio")
        return found

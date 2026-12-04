"""Market catalog, snapshots, and completed candles."""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.constants import CANDLE_LIMIT_MAX, GRANULARITY_SECONDS, QUOTE_PREFERENCE, TRADEABLE_QUOTES
from app.domain.time import utcnow
from app.exchange.base import Exchange
from app.exchange.candles import completed_candles
from app.exchange.eligibility import ineligibility_reasons
from app.exchange.errors import ExchangeError
from app.exchange.types import Product
from app.models import Asset, MarketSnapshot, OhlcvCandle


def choose_product(products: tuple[Product, ...] | list[Product], symbol: str) -> Product | None:
    matches = [
        product
        for product in products
        if product.base_currency.upper() == symbol.upper() and product.quote_currency in TRADEABLE_QUOTES
    ]
    for quote in QUOTE_PREFERENCE:
        for product in matches:
            if product.quote_currency == quote:
                return product
    return None


def refresh_market(
    db: Session, exchange: Exchange, whitelist: list[str], *, as_whitelist: bool = True
) -> list[Asset]:
    products = exchange.list_spot_products()
    now = utcnow()
    rows: list[Asset] = []
    for symbol in whitelist:
        product = choose_product(products, symbol)
        row = _upsert_asset(
            db, symbol, product, exchange.name, exchange.is_mock, now, is_whitelist=as_whitelist
        )
        rows.append(row)
        db.flush()
        _snapshot(db, row, product, exchange, now)
    return rows


def latest_prices(db: Session) -> dict[str, Decimal]:
    rows = db.scalars(select(MarketSnapshot).order_by(MarketSnapshot.observed_at.desc(), MarketSnapshot.id.desc())).all()
    prices: dict[str, Decimal] = {}
    for row in rows:
        if row.symbol not in prices and row.price is not None:
            prices[row.symbol] = row.price
    return prices


def sync_candle_history(
    db: Session,
    exchange: Exchange,
    product_id: str,
    granularity: str,
    count: int,
    now=None,
) -> int:
    """Store completed candles, requesting at most 350 per exchange call.

    Coinbase returns at most 350 candles per request. Older history is loaded
    by moving the window end to the oldest candle already received.
    """

    now = now or utcnow()
    seconds = GRANULARITY_SECONDS[granularity]
    remaining = count
    end = now
    oldest_seen = None
    pages = 0
    while remaining > 0 and pages < 20:
        page_limit = min(CANDLE_LIMIT_MAX, remaining)
        start = end - timedelta(seconds=seconds * page_limit)
        raw = exchange.get_candles(
            product_id,
            str(int(start.timestamp())),
            str(int(end.timestamp())),
            granularity,
            page_limit,
        )
        closed = completed_candles(raw, granularity, now)
        if not closed:
            break
        oldest = closed[0].start
        if oldest_seen is not None and oldest >= oldest_seen:
            break
        for candle in closed:
            _upsert_candle(db, product_id, granularity, candle, exchange.name)
        oldest_seen = oldest
        remaining -= len(closed)
        pages += 1
        if len(raw) < page_limit:
            break
        end = oldest
    return count - remaining


def fetch_completed_candles(
    db: Session,
    exchange: Exchange,
    product_id: str,
    granularity: str,
    limit: int,
) -> tuple[OhlcvCandle, ...]:
    now = utcnow()
    seconds = GRANULARITY_SECONDS[granularity]
    end = now
    start = end - timedelta(seconds=seconds * limit)
    raw = exchange.get_candles(
        product_id,
        str(int(start.timestamp())),
        str(int(end.timestamp())),
        granularity,
        limit,
    )
    closed = completed_candles(raw, granularity, now)
    return tuple(_upsert_candle(db, product_id, granularity, candle, exchange.name) for candle in closed)


def _upsert_candle(db: Session, product_id: str, granularity: str, candle, source: str) -> OhlcvCandle:
    existing = db.scalar(
        select(OhlcvCandle).where(
            OhlcvCandle.product_id == product_id,
            OhlcvCandle.granularity == granularity,
            OhlcvCandle.open_time == candle.start,
        )
    )
    if existing is None:
        existing = OhlcvCandle(
            product_id=product_id,
            granularity=granularity,
            open_time=candle.start,
            open=candle.open,
            high=candle.high,
            low=candle.low,
            close=candle.close,
            volume=candle.volume,
            is_complete=True,
            source=source,
        )
        db.add(existing)
        return existing
    existing.open = candle.open
    existing.high = candle.high
    existing.low = candle.low
    existing.close = candle.close
    existing.volume = candle.volume
    existing.is_complete = True
    existing.source = source
    return existing


def _upsert_asset(
    db: Session,
    symbol: str,
    product: Product | None,
    exchange_name: str,
    is_mock: bool,
    now,
    *,
    is_whitelist: bool = True,
) -> Asset:
    row = db.scalar(select(Asset).where(Asset.symbol == symbol))
    if product is None:
        reasons = ["not_listed"]
        eligible = False
    else:
        reasons = ineligibility_reasons(product)
        eligible = not reasons
    if row is None:
        row = Asset(
            symbol=symbol,
            display_name=product.base_name if product else symbol,
            is_cash=False,
            is_whitelist=is_whitelist,
            eligible=eligible,
            ineligibility_reasons=reasons,
            trading_disabled=bool(product and product.trading_disabled),
            limit_only=bool(product and product.limit_only),
            exchange=exchange_name,
            is_mock=is_mock,
            updated_at=now,
        )
        db.add(row)
    row.display_name = product.base_name if product else symbol
    row.product_id = product.product_id if product else None
    row.quote_currency = product.quote_currency if product else None
    row.product_type = product.product_type if product else None
    row.status = product.status if product else None
    row.is_cash = False
    row.is_whitelist = is_whitelist
    row.eligible = eligible
    row.ineligibility_reasons = reasons
    row.trading_disabled = bool(product and product.trading_disabled)
    row.limit_only = bool(product and product.limit_only)
    row.base_increment = product.base_increment if product else None
    row.quote_increment = product.quote_increment if product else None
    row.base_min_size = product.base_min_size if product else None
    row.quote_min_size = product.quote_min_size if product else None
    row.exchange = exchange_name
    row.is_mock = is_mock
    row.updated_at = now
    return row


def _snapshot(db: Session, asset: Asset, product: Product | None, exchange: Exchange, now) -> None:
    price = product.price if product else None
    bid = ask = spread_abs = spread_bps = None
    if product and price is not None and not exchange.is_mock and asset.eligible:
        try:
            book = exchange.get_product_book(product.product_id, limit=1)
        except ExchangeError:
            book = None
        if book and book.bids and book.asks:
            bid = book.bids[0].price
            ask = book.asks[0].price
            spread_abs = book.spread_absolute if book.spread_absolute is not None else ask - bid
            spread_bps = book.spread_bps
    elif price is not None and exchange.is_mock:
        half = price * Decimal("0.00025")
        bid = price - half
        ask = price + half
        spread_abs = ask - bid
        spread_bps = Decimal("5")
    db.add(
        MarketSnapshot(
            asset_id=asset.id,
            symbol=asset.symbol,
            product_id=product.product_id if product else None,
            price=price,
            bid=bid,
            ask=ask,
            spread_absolute=spread_abs,
            spread_bps=spread_bps,
            volume_24h=product.volume_24h if product else None,
            price_change_24h_pct=product.price_change_24h_pct if product else None,
            source=exchange.name,
            is_mock=exchange.is_mock,
            observed_at=now,
        )
    )

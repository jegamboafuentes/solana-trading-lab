"""Parse official Advanced Trade JSON into venue-neutral types.

Portfolio spot quantities are documented as JSON numbers. Those fields are
flagged so callers know a binary float already touched the value.
"""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from app.domain.money import came_from_float, to_decimal
from app.exchange.types import (
    BalanceLine,
    Candle,
    ExchangeOrder,
    FeeSummary,
    Fill,
    KeyPermissions,
    OrderBook,
    OrderBookLevel,
    PortfolioBreakdown,
    PortfolioRef,
    Product,
)


def as_mapping(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        converted = to_dict()
        if isinstance(converted, dict):
            return converted
    if hasattr(value, "__dict__"):
        return {key: item for key, item in vars(value).items() if not key.startswith("_")}
    raise TypeError("response is not a mapping")


def parse_time(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value)
    if text.isdigit():
        return datetime.fromtimestamp(int(text), tz=timezone.utc)
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _bool(value: Any) -> bool:
    return bool(value)


def _required_decimal(value: Any) -> Decimal:
    parsed = to_decimal(value)
    if parsed is None:
        raise ValueError("missing decimal field")
    return parsed


def _money_amount(raw: Any, float_flag: list[bool]) -> tuple[str | None, Any]:
    if not isinstance(raw, dict):
        return None, None
    if came_from_float(raw.get("value")):
        float_flag.append(True)
    return raw.get("currency"), to_decimal(raw.get("value"))


def parse_permissions(raw: Any) -> KeyPermissions:
    data = as_mapping(raw)
    portfolio = data.get("portfolio_uuid") or None
    return KeyPermissions(
        can_view=bool(data.get("can_view")),
        can_trade=bool(data.get("can_trade")),
        can_transfer=bool(data.get("can_transfer")),
        portfolio_uuid=str(portfolio) if portfolio else None,
        portfolio_type=data.get("portfolio_type") or None,
    )


def parse_portfolio_ref(raw: Any) -> PortfolioRef:
    data = as_mapping(raw)
    return PortfolioRef(
        uuid=str(data.get("uuid") or ""),
        name=str(data.get("name") or ""),
        portfolio_type=str(data.get("type") or ""),
        deleted=bool(data.get("deleted")),
    )


def parse_product(raw: Any) -> Product:
    data = as_mapping(raw)
    base = data.get("base_currency_id") or data.get("base_display_symbol") or ""
    quote = data.get("quote_currency_id") or data.get("quote_display_symbol") or ""
    return Product(
        product_id=str(data.get("product_id") or ""),
        base_currency=str(base),
        quote_currency=str(quote),
        base_name=str(data.get("base_name") or base),
        price=to_decimal(data.get("price")),
        price_change_24h_pct=to_decimal(data.get("price_percentage_change_24h")),
        volume_24h=to_decimal(data.get("volume_24h")),
        status=str(data.get("status") or ""),
        product_type=str(data.get("product_type") or "SPOT"),
        trading_disabled=_bool(data.get("trading_disabled")),
        is_disabled=_bool(data.get("is_disabled")),
        cancel_only=_bool(data.get("cancel_only")),
        view_only=_bool(data.get("view_only")),
        limit_only=_bool(data.get("limit_only")),
        auction_mode=_bool(data.get("auction_mode")),
        base_increment=to_decimal(data.get("base_increment")),
        quote_increment=to_decimal(data.get("quote_increment")),
        base_min_size=to_decimal(data.get("base_min_size")),
        quote_min_size=to_decimal(data.get("quote_min_size")),
    )


def parse_breakdown(raw: Any) -> PortfolioBreakdown:
    data = as_mapping(raw)
    breakdown = as_mapping(data.get("breakdown")) if "breakdown" in data else data
    float_flag: list[bool] = []
    portfolio = parse_portfolio_ref(breakdown.get("portfolio") or {})
    balances_raw = as_mapping(breakdown.get("portfolio_balances"))
    _, reported_total = _money_amount(balances_raw.get("total_balance"), float_flag)
    currency = None
    total_raw = balances_raw.get("total_balance")
    if isinstance(total_raw, dict):
        currency = total_raw.get("currency")

    lines: list[BalanceLine] = []
    for position in breakdown.get("spot_positions") or []:
        item = as_mapping(position)
        asset = str(item.get("asset") or "")
        if not asset:
            continue
        total_value = item.get("total_balance_crypto")
        available_value = item.get("available_to_trade_crypto")
        from_float = came_from_float(total_value) or came_from_float(available_value)
        if from_float:
            float_flag.append(True)
        total = to_decimal(total_value)
        if total is None:
            total = Decimal("0")
        available = to_decimal(available_value)
        if available is None:
            available = total
        hold = total - available
        entry_raw = item.get("average_entry_price")
        entry = None
        if isinstance(entry_raw, dict):
            if came_from_float(entry_raw.get("value")):
                float_flag.append(True)
            entry = to_decimal(entry_raw.get("value"))
        lines.append(
            BalanceLine(
                asset=asset,
                total=total,
                available=available,
                hold=hold,
                is_cash=bool(item.get("is_cash")),
                account_uuid=item.get("account_uuid") or None,
                average_entry_price=entry,
                quantity_from_float=from_float,
            )
        )
    return PortfolioBreakdown(
        portfolio=portfolio,
        balances=tuple(lines),
        reported_total_value=reported_total,
        reported_total_currency=str(currency) if currency else None,
        used_float_fields=bool(float_flag),
    )


def parse_account(raw: Any) -> BalanceLine:
    data = as_mapping(raw)
    available_raw = as_mapping(data.get("available_balance"))
    hold_raw = as_mapping(data.get("hold"))
    available = to_decimal(available_raw.get("value"))
    if available is None:
        available = Decimal("0")
    hold = to_decimal(hold_raw.get("value"))
    if hold is None:
        hold = Decimal("0")
    currency = str(data.get("currency") or available_raw.get("currency") or "")
    cash = currency in {"USD", "USDC"}
    return BalanceLine(
        asset=currency,
        total=available + hold,
        available=available,
        hold=hold,
        is_cash=cash,
        account_uuid=data.get("uuid") or None,
    )


def parse_candle(raw: Any) -> Candle:
    data = as_mapping(raw)
    start = parse_time(data.get("start"))
    if start is None:
        raise ValueError("candle is missing start")
    return Candle(
        start=start,
        open=_required_decimal(data.get("open")),
        high=_required_decimal(data.get("high")),
        low=_required_decimal(data.get("low")),
        close=_required_decimal(data.get("close")),
        volume=_required_decimal(data.get("volume")),
    )


def parse_order_book(raw: Any) -> OrderBook:
    data = as_mapping(raw)
    book = as_mapping(data.get("pricebook"))

    def levels(key: str) -> tuple[OrderBookLevel, ...]:
        parsed: list[OrderBookLevel] = []
        for level in book.get(key) or []:
            item = as_mapping(level)
            price = to_decimal(item.get("price"))
            size = to_decimal(item.get("size"))
            if price is None or size is None:
                continue
            parsed.append(OrderBookLevel(price=price, size=size))
        return tuple(parsed)

    return OrderBook(
        product_id=str(book.get("product_id") or ""),
        bids=levels("bids"),
        asks=levels("asks"),
        time=parse_time(book.get("time")),
        spread_bps=to_decimal(data.get("spread_bps")),
        spread_absolute=to_decimal(data.get("spread_absolute")),
    )


def parse_fee_summary(raw: Any) -> FeeSummary:
    data = as_mapping(raw)
    tier = as_mapping(data.get("fee_tier"))
    return FeeSummary(
        taker_fee_rate=to_decimal(tier.get("taker_fee_rate")),
        maker_fee_rate=to_decimal(tier.get("maker_fee_rate")),
        pricing_tier=tier.get("pricing_tier") or None,
        is_mock=False,
        note="Rates come from Coinbase Get Transaction Summary for this API key.",
    )


def parse_preview(raw: Any) -> "OrderPreview":
    from app.exchange.types import OrderPreview

    data = as_mapping(raw)
    errs = data.get("errs")
    if errs is None:
        errs = getattr(raw, "errs", None) or []
    messages: list[str] = []
    for item in errs:
        if isinstance(item, str):
            messages.append(item)
            continue
        mapped = as_mapping(item)
        messages.append(
            str(mapped.get("error") or mapped.get("message") or mapped.get("preview_failure_reason") or "preview_rejected")
        )
    error = data.get("error_response") or getattr(raw, "error_response", None)
    if error:
        messages.append("preview_rejected")
    return OrderPreview(
        accepted=not messages,
        base_size=to_decimal(data.get("base_size")),
        quote_size=to_decimal(data.get("quote_size")),
        commission=to_decimal(data.get("commission_total")),
        errors=tuple(messages),
    )


def parse_created_order(raw: Any) -> ExchangeOrder:
    data = as_mapping(raw)
    success = data.get("success_response") or getattr(raw, "success_response", None) or {}
    success = as_mapping(success)
    order_id = str(success.get("order_id") or data.get("order_id") or "")
    if not order_id:
        raise ValueError("missing order id")
    return ExchangeOrder(
        order_id=order_id,
        product_id=str(success.get("product_id") or data.get("product_id") or ""),
        side=str(success.get("side") or data.get("side") or ""),
        status=str(data.get("status") or "SUBMITTED"),
        client_order_id=success.get("client_order_id") or data.get("client_order_id") or None,
        filled_size=to_decimal(data.get("filled_size")),
        average_filled_price=to_decimal(data.get("average_filled_price")),
    )


def parse_cancelled_ids(raw: Any) -> tuple[str, ...]:
    data = as_mapping(raw)
    cancelled: list[str] = []
    for item in data.get("results") or []:
        row = as_mapping(item)
        if row.get("success") and row.get("order_id"):
            cancelled.append(str(row["order_id"]))
    return tuple(cancelled)


def parse_order(raw: Any) -> ExchangeOrder:
    data = as_mapping(raw)
    return ExchangeOrder(
        order_id=str(data.get("order_id") or ""),
        product_id=str(data.get("product_id") or ""),
        side=str(data.get("side") or ""),
        status=str(data.get("status") or ""),
        client_order_id=data.get("client_order_id") or None,
        filled_size=to_decimal(data.get("filled_size")),
        average_filled_price=to_decimal(data.get("average_filled_price")),
    )


def parse_fill(raw: Any) -> Fill:
    data = as_mapping(raw)
    trade_time = parse_time(data.get("trade_time"))
    if trade_time is None:
        raise ValueError("fill is missing trade_time")
    return Fill(
        entry_id=str(data.get("entry_id") or ""),
        trade_id=str(data.get("trade_id") or ""),
        order_id=str(data.get("order_id") or ""),
        product_id=str(data.get("product_id") or ""),
        side=str(data.get("side") or ""),
        price=_required_decimal(data.get("price")),
        size=_required_decimal(data.get("size")),
        commission=_required_decimal(data.get("commission")),
        liquidity_indicator=str(data.get("liquidity_indicator") or ""),
        trade_time=trade_time,
    )

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.domain.constants import MOCK_SOL_USD
from app.domain.valuation import Holding, max_drawdown_ratio, net_return_pct, value_holdings
from app.exchange.candles import completed_candles
from app.exchange.eligibility import ineligibility_reasons, is_eligible
from app.exchange.parsing import parse_breakdown, parse_product
from app.exchange.types import Candle, Product


def _product(**overrides) -> Product:
    base = dict(
        product_id="SOL-USD",
        base_currency="SOL",
        quote_currency="USD",
        base_name="Solana",
        price=Decimal("70.37"),
        price_change_24h_pct=Decimal("1"),
        volume_24h=Decimal("10"),
        status="online",
        product_type="SPOT",
        trading_disabled=False,
        is_disabled=False,
        cancel_only=False,
        view_only=False,
        limit_only=False,
        auction_mode=False,
        base_increment=Decimal("0.00000001"),
        quote_increment=Decimal("0.01"),
        base_min_size=Decimal("0.00000001"),
        quote_min_size=Decimal("1"),
    )
    base.update(overrides)
    return Product(**base)


def test_paper_sol_marks_to_exact_product():
    book = value_holdings(
        [Holding("SOL", Decimal("0.777"), is_cash=False, average_entry_price=MOCK_SOL_USD), Holding("USD", Decimal("0"), is_cash=True)],
        {"SOL": MOCK_SOL_USD},
    )
    assert book.total == Decimal("0.777") * MOCK_SOL_USD
    assert book.total == Decimal("54.67749")
    assert book.unrealized == Decimal("0")
    assert book.cash == Decimal("0")
    assert net_return_pct(book.total, book.total) == Decimal("0")


def test_missing_price_does_not_invent_a_total():
    book = value_holdings([Holding("SOL", Decimal("0.777"), is_cash=False)], {})
    assert book.total is None
    assert book.invested is None


def test_usdc_without_a_price_uses_a_flagged_peg():
    book = value_holdings([Holding("USDC", Decimal("25"), is_cash=True)], {})
    assert book.total == Decimal("25")
    assert book.usdc_peg_assumed is True


def test_max_drawdown_ratio():
    assert max_drawdown_ratio([Decimal("100"), Decimal("80"), Decimal("90")]) == Decimal("0.2")


def test_disabled_and_auction_products_are_ineligible():
    assert is_eligible(_product())
    assert "trading_disabled" in ineligibility_reasons(_product(trading_disabled=True))
    assert "auction_mode" in ineligibility_reasons(_product(auction_mode=True))
    assert "not_spot" in ineligibility_reasons(_product(product_type="FUTURE"))
    assert "status_not_online" in ineligibility_reasons(_product(status="delisted"))


def test_open_candle_is_dropped():
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    closed = Candle(now - timedelta(hours=1), Decimal("1"), Decimal("1"), Decimal("1"), Decimal("1"), Decimal("1"))
    still_open = Candle(now, Decimal("1"), Decimal("1"), Decimal("1"), Decimal("1"), Decimal("1"))
    kept = completed_candles((still_open, closed), "ONE_HOUR", now)
    assert kept == (closed,)


def test_breakdown_flags_json_numbers():
    parsed = parse_breakdown(
        {
            "breakdown": {
                "portfolio": {"uuid": "p", "name": "Lab", "type": "DEFAULT", "deleted": False},
                "portfolio_balances": {"total_balance": {"value": "54.68", "currency": "USD"}},
                "spot_positions": [
                    {
                        "asset": "SOL",
                        "total_balance_crypto": 0.777,
                        "available_to_trade_crypto": 0.777,
                        "is_cash": False,
                    }
                ],
            }
        }
    )
    assert parsed.used_float_fields is True
    assert parsed.balances[0].quantity_from_float is True
    assert parsed.balances[0].total == Decimal("0.777")
    assert parsed.reported_total_value == Decimal("54.68")


def test_product_parser_reads_official_field_names():
    product = parse_product(
        {
            "product_id": "BONK-USD",
            "price": "0.00002150",
            "price_percentage_change_24h": "4.2",
            "volume_24h": "10",
            "base_increment": "0.1",
            "quote_increment": "0.00000001",
            "quote_min_size": "1",
            "base_min_size": "1",
            "base_name": "Bonk",
            "status": "online",
            "trading_disabled": False,
            "is_disabled": False,
            "cancel_only": False,
            "limit_only": False,
            "view_only": False,
            "auction_mode": False,
            "base_currency_id": "BONK",
            "quote_currency_id": "USD",
            "product_type": "SPOT",
        }
    )
    assert product.base_currency == "BONK"
    assert product.price == Decimal("0.00002150")
    assert is_eligible(product)

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.domain.indicators import IndicatorReading
from app.domain.paper import fill_price, settle_fill
from app.domain.risk import OrderIntent, RiskLimits, review_order
from app.domain.strategies import BUY, HOLD, NO_TRADE, SELL, decide_breakout, decide_mean_reversion, decide_momentum
from app.exchange.types import Candle
from app.services.cycle import _stop, _target


def _reading(**overrides) -> IndicatorReading:
    values = dict(
        close=Decimal("100"),
        rsi_14=Decimal("60"),
        ema_9=Decimal("101"),
        ema_21=Decimal("99"),
        ema_50=None,
        ema_200=None,
        macd=None,
        macd_signal=None,
        macd_hist=None,
        bb_upper=Decimal("110"),
        bb_middle=Decimal("100"),
        bb_lower=Decimal("90"),
        atr_14=None,
        relative_volume=Decimal("2"),
        roc=Decimal("1"),
        support=None,
        resistance=None,
    )
    values.update(overrides)
    return IndicatorReading(**values)


def _limits(**overrides) -> RiskLimits:
    values = dict(
        emergency_stop=False,
        block_new_entries=False,
        max_position_allocation_pct=Decimal("50"),
        max_capital_allocation_pct=Decimal("100"),
        max_open_positions=3,
        max_daily_loss_pct=Decimal("10"),
        max_drawdown_pct=Decimal("25"),
        cooldown_seconds=900,
        max_spread_bps=Decimal("50"),
        stop_loss_pct=Decimal("8"),
        take_profit_pct=Decimal("15"),
    )
    values.update(overrides)
    return RiskLimits(**values)


def _intent(**overrides) -> OrderIntent:
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    values = dict(
        side="BUY",
        requested_quantity=Decimal("1"),
        price=Decimal("100"),
        fee_rate=Decimal("0.006"),
        is_exit=False,
        opens_new_position=True,
        duplicate=False,
        spread_bps=Decimal("5"),
        base_available=Decimal("1"),
        quote_available=Decimal("1000"),
        base_increment=Decimal("0.01"),
        base_min_size=Decimal("0.01"),
        quote_min_size=Decimal("1"),
        existing_position_notional=Decimal("0"),
        invested_notional=Decimal("0"),
        equity=Decimal("1000"),
        peak_equity=Decimal("1000"),
        day_start_equity=Decimal("1000"),
        open_positions=0,
        last_order_at=None,
        now=now,
    )
    values.update(overrides)
    return OrderIntent(**values)


def test_momentum_buy_sell_hold_and_no_trade():
    assert decide_momentum(_reading()).action == BUY
    assert decide_momentum(_reading(ema_9=Decimal("90"), ema_21=Decimal("100"), roc=Decimal("-1"))).action == SELL
    assert decide_momentum(_reading(rsi_14=Decimal("80"))).action == HOLD
    assert decide_momentum(_reading(rsi_14=None)).action == NO_TRADE


def test_mean_reversion_and_breakout_use_only_the_supplied_window():
    assert decide_mean_reversion(_reading(close=Decimal("89"), rsi_14=Decimal("20"))).action == BUY
    assert decide_mean_reversion(_reading(close=Decimal("101"), rsi_14=Decimal("60"))).action == SELL
    assert decide_mean_reversion(_reading(close=Decimal("95"), rsi_14=Decimal("40"))).action == HOLD
    candles = [
        Candle(
            start=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=index),
            open=Decimal("100"),
            high=Decimal("101"),
            low=Decimal("99"),
            close=Decimal("100"),
            volume=Decimal("10"),
        )
        for index in range(21)
    ]
    breakout = candles[-1]
    candles[-1] = Candle(breakout.start, Decimal("100"), Decimal("130"), Decimal("100"), Decimal("125"), Decimal("40"))
    assert decide_breakout(candles, _reading(close=Decimal("125"), relative_volume=Decimal("2"))).action == BUY
    assert decide_breakout(candles[:-1], _reading()).action == NO_TRADE


def test_sell_price_pays_the_bid_minus_slippage_and_the_fee():
    price = fill_price("SELL", bid=Decimal("70"), ask=Decimal("71"), mid=Decimal("70.5"))
    assert price == Decimal("70") * (Decimal("1") - Decimal("5") / Decimal("10000"))
    fill = settle_fill("SELL", Decimal("0.1"), price, Decimal("0.006"), Decimal("70.37"))
    assert fill.quote_delta == fill.notional - fill.fee
    assert fill.base_delta == Decimal("-0.1")
    assert fill.realized_pnl == (price - Decimal("70.37")) * Decimal("0.1") - fill.fee
    assert fill.fee > 0


def test_risk_rejects_duplicate_stop_drawdown_and_sizes_a_partial_sell():
    assert review_order(_intent(duplicate=True), _limits()).reason == "duplicate_client_order_id"
    assert review_order(_intent(), _limits(emergency_stop=True)).reason == "emergency_stop"
    assert review_order(_intent(side="SELL", is_exit=True), _limits(emergency_stop=True)).reason == "emergency_stop"
    assert review_order(_intent(), _limits(block_new_entries=True)).reason == "books_unreconciled"
    assert review_order(_intent(side="SELL", is_exit=True), _limits(block_new_entries=True)).allowed is True
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    cooling = review_order(_intent(last_order_at=now - timedelta(seconds=10), now=now), _limits())
    assert cooling.reason == "cooldown"
    exit_while_cooling = review_order(
        _intent(side="SELL", is_exit=True, last_order_at=now - timedelta(seconds=10), now=now),
        _limits(),
    )
    assert exit_while_cooling.allowed is True
    daily = review_order(_intent(equity=Decimal("900"), day_start_equity=Decimal("1000")), _limits())
    assert daily.reason == "daily_loss"
    drawn = review_order(
        _intent(equity=Decimal("700"), peak_equity=Decimal("1000"), day_start_equity=Decimal("700")),
        _limits(),
    )
    assert drawn.reason == "drawdown"
    wide = review_order(_intent(spread_bps=Decimal("80")), _limits())
    assert wide.reason == "wide_spread"
    crowded = review_order(_intent(open_positions=3), _limits())
    assert crowded.reason == "max_open_positions"
    partial = review_order(_intent(side="SELL", is_exit=True, requested_quantity=Decimal("5"), base_available=Decimal("0.777")), _limits())
    assert partial.allowed is True
    assert partial.reason == "partial_fill"
    assert partial.quantity == Decimal("0.77")
    assert review_order(_intent(quote_available=Decimal("0")), _limits()).reason == "insufficient_quote"


def test_stop_and_target_follow_the_stored_profile():
    limits = _limits()
    assert _stop(Decimal("100"), limits) == Decimal("92")
    assert _target(Decimal("100"), limits) == Decimal("115")


def test_paper_cycle_is_repeatable_and_cannot_drive_a_balance_negative(client, auth):
    first = client.post("/api/paper/cycle", headers=auth)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["mode"] == "paper"
    assert body["live_trading_enabled"] is False
    assert body["halted"] is None
    assert "Coinbase is not sent an order" in body["note"]
    assert any(signal["signal"] in {"BUY", "SELL", "HOLD", "NO_TRADE"} for signal in body["signals"])
    assert any("stale" not in signal["reason"] for signal in body["signals"])
    overview = client.get("/api/overview", headers=auth).json()
    quantities = {item["asset"]: Decimal(item["quantity"]) for item in overview["paper"]["balances"]}
    assert quantities["SOL"] >= 0
    assert quantities["USD"] >= 0
    assert overview["execution"]["enabled"] is False
    trades_after_first = client.get("/api/paper/history", headers=auth).json()["trades"]
    second = client.post("/api/paper/cycle", headers=auth)
    assert second.status_code == 200, second.text
    trades_after_second = client.get("/api/paper/history", headers=auth).json()["trades"]
    assert len(trades_after_second) == len(trades_after_first)
    assert client.get("/api/positions", headers=auth).status_code == 200


def test_emergency_stop_blocks_the_paper_cycle(client, auth):
    updated = client.put("/api/settings", headers=auth, json={"emergency_stop": True})
    assert updated.status_code == 200, updated.text
    body = client.post("/api/paper/cycle", headers=auth).json()
    assert body["halted"] == "emergency_stop"
    assert body["fills"] == []
    assert client.get("/api/paper/history", headers=auth).json()["trades"] == []

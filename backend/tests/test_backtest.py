from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.domain.backtest import find_gaps, replay_book, sample_windows, signal_at
from app.domain.paper import fill_price
from app.domain.risk import RiskLimits
from app.exchange.types import Candle


def _candles(count: int, step_hours: int = 1, close: Decimal = Decimal("100")) -> list[Candle]:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    step = timedelta(hours=step_hours)
    candles = []
    for index in range(count):
        price = close + Decimal(index)
        candles.append(
            Candle(
                start=start + step * index,
                open=price - Decimal("0.5"),
                high=price + Decimal("1"),
                low=price - Decimal("1"),
                close=price,
                volume=Decimal("10"),
            )
        )
    return candles


def _limits() -> RiskLimits:
    return RiskLimits(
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


def test_windows_cover_the_series_without_overlap():
    windows = {item.name: item for item in sample_windows(10)}
    assert (windows["train"].start_index, windows["train"].end_index) == (0, 6)
    assert (windows["validation"].start_index, windows["validation"].end_index) == (6, 8)
    assert (windows["out_of_sample"].start_index, windows["out_of_sample"].end_index) == (8, 10)
    assert windows["walk_forward_1"].start_index == 6
    assert windows["train"].end_index == windows["validation"].start_index
    assert windows["validation"].end_index == windows["out_of_sample"].start_index


def test_a_missing_hour_is_reported_and_not_filled():
    candles = _candles(2, step_hours=2)
    gaps = find_gaps("SOL-USD", candles, "ONE_HOUR")
    assert gaps[0].missing_bars == 1
    window = sample_windows(2)
    assert window == ()
    from app.domain.backtest import SampleWindow

    replay = replay_book(
        candles,
        SampleWindow("custom", 0, 2),
        ("momentum",),
        limits=_limits(),
        fee_rate=Decimal("0.006"),
        starting_sol=Decimal("0.777"),
        granularity="ONE_HOUR",
    )
    assert len(replay.equity) == 2
    assert replay.trades == 0


def test_future_bars_do_not_change_an_earlier_signal():
    candles = _candles(30)
    original = [signal_at(candles, index, "momentum") for index in range(20)]
    crashed = list(candles)
    last = crashed[-1]
    crashed[-1] = Candle(last.start, Decimal("1"), Decimal("1"), Decimal("1"), Decimal("1"), Decimal("1"))
    assert [signal_at(crashed, index, "momentum") for index in range(20)] == original


def test_hold_sol_is_the_price_change_and_hold_usd_pays_the_conversion():
    candles = _candles(10)
    window = sample_windows(10)[0]
    limits = _limits()
    held = replay_book(candles, window, (), limits=limits, fee_rate=Decimal("0.006"), starting_sol=Decimal("0.777"), granularity="ONE_HOUR", hold="sol")
    assert held.ending == Decimal("0.777") * candles[window.end_index - 1].close
    assert held.fees == 0
    cash = replay_book(candles, window, (), limits=limits, fee_rate=Decimal("0.006"), starting_sol=Decimal("0.777"), granularity="ONE_HOUR", hold="usd")
    price = fill_price("SELL", bid=None, ask=None, mid=candles[0].close)
    assert price is not None
    assert cash.ending < Decimal("0.777") * candles[0].close
    assert cash.fees > 0
    assert cash.slippage > 0


def test_backtest_does_not_change_the_paper_book(client, auth):
    assert client.post("/api/backtest", headers=auth).status_code == 409
    assert client.post("/api/market/scan", headers=auth).status_code == 200
    before = client.get("/api/overview", headers=auth).json()["paper"]["balances"]
    response = client.post("/api/backtest", headers=auth)
    assert response.status_code == 200, response.text
    body = response.json()
    names = {book["strategy_key"] for book in body["books"]}
    assert {"hold_sol", "hold_usd", "momentum", "mean_reversion", "breakout", "combined"} <= names
    out_of_sample = next(window for window in body["books"][0]["windows"] if window["name"] == "out_of_sample")
    assert out_of_sample["metrics"]["infrastructure_cost"] == "0"
    assert out_of_sample["metrics"]["ai_cost"] == "0"
    assert "walk_forward_1" in {window["name"] for window in body["books"][0]["windows"]}
    after = client.get("/api/overview", headers=auth).json()["paper"]["balances"]
    assert after == before
    assert client.get("/api/backtest", headers=auth).status_code == 200

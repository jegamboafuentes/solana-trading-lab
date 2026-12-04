"""Phase 5. Orders stay on the mock venue. The process flag that would submit to Coinbase stays off."""

from decimal import Decimal

from app.domain.strategies import StrategyDecision
from app.exchange.coinbase import CoinbaseReadOnlyExchange
from app.exchange.errors import ExchangeError
from app.exchange.mock import EXPERIMENTAL_PORTFOLIO, MockExchange
from app.exchange.types import BalanceLine, KeyPermissions, OrderRequest
from app.models import ApplicationSetting, PaperBalance
from app.services.execution import cancel_live_order, paper_quantity, submit_live_order
from app.services.portfolio import quantities_match
from app.services.scheduler import CycleRunner


class TradingMock(MockExchange):
    def get_key_permissions(self):
        return KeyPermissions(True, True, False, EXPERIMENTAL_PORTFOLIO, "DEFAULT")


class DownExchange(MockExchange):
    def get_fee_summary(self):
        raise ExchangeError("down")


def test_float_breakdown_accepts_small_drift_and_rejects_a_real_gap():
    close = (
        BalanceLine("USDC", Decimal("10.0000004"), Decimal("10.0000004"), Decimal("0"), True, quantity_from_float=True),
    )
    account = (BalanceLine("USDC", Decimal("10"), Decimal("10"), Decimal("0"), True),)
    assert quantities_match(close, account) is True
    gap = (BalanceLine("USDC", Decimal("10.01"), Decimal("10.01"), Decimal("0"), True, quantity_from_float=True),)
    assert quantities_match(gap, account) is False
    strings = (BalanceLine("SOL", Decimal("1.0000001"), Decimal("1"), Decimal("0"), False),)
    other = (BalanceLine("SOL", Decimal("1"), Decimal("1"), Decimal("0"), False),)
    assert quantities_match(strings, other) is False


def test_disabled_coinbase_client_does_not_call_order_methods():
    client = _FakeClient()
    exchange = CoinbaseReadOnlyExchange(client, orders_enabled=False)
    request = _request()
    try:
        exchange.preview_market_order(request)
        raised = False
    except ExchangeError:
        raised = True
    assert raised is True
    assert client.calls == []


def test_enabled_coinbase_client_maps_preview_place_and_cancel_to_the_sdk():
    client = _FakeClient()
    exchange = CoinbaseReadOnlyExchange(client, orders_enabled=True)
    request = _request()
    preview = exchange.preview_market_order(request)
    assert preview.accepted is True
    placed = exchange.place_market_order(request)
    assert placed.order_id == "ord-1"
    cancelled = exchange.cancel_orders(("ord-1",))
    assert cancelled == ("ord-1",)
    names = [call[0] for call in client.calls]
    assert names == ["preview_market_order", "market_order_buy", "cancel_orders"]
    assert client.calls[1][2]["quote_size"] == "1"


def test_submit_persists_the_client_id_and_a_retry_does_not_place_again(client):
    venue = TradingMock()
    _arm(client)
    from app.config import get_settings
    from app.database import SessionLocal

    request = _request()
    with SessionLocal() as db:
        first = submit_live_order(db, venue, get_settings(), request)
        second = submit_live_order(db, venue, get_settings(), request)
    assert first["placed"] is True
    assert second["placed"] is False
    assert second["adopted"] is True
    assert venue.place_calls == 1
    assert venue.preview_calls == 1


def test_preview_rejection_does_not_place(client):
    venue = TradingMock()
    venue.preview_errors = ("INSUFFICIENT_FUND",)
    _arm(client)
    from app.config import get_settings
    from app.database import SessionLocal

    with SessionLocal() as db:
        result = submit_live_order(db, venue, get_settings(), _request("live-preview"))
    assert result["preview_rejected"] is True
    assert venue.place_calls == 0


def test_cancel_uses_the_stored_venue_id(client):
    venue = TradingMock()
    _arm(client)
    from app.config import get_settings
    from app.database import SessionLocal

    with SessionLocal() as db:
        submit_live_order(db, venue, get_settings(), _request("live-cancel"))
        result = cancel_live_order(db, venue, get_settings(), "live-cancel")
    assert result["cancelled"] == ["mock-1"]
    assert venue.cancel_calls == 1


def test_paper_worker_does_not_place_and_emergency_stop_skips_it(client, auth):
    venue = MockExchange()
    from app.database import SessionLocal

    runner = CycleRunner()
    with SessionLocal() as db:
        result = runner.run_once(db, venue)
    assert result["placed"] is False
    assert venue.place_calls == 0
    assert venue.preview_calls == 0
    stopped = client.put("/api/settings", headers=auth, json={"emergency_stop": True})
    assert stopped.status_code == 200
    with SessionLocal() as db:
        halted = runner.run_once(db, venue)
    assert halted["halted"] == "emergency_stop"
    assert venue.place_calls == 0


def test_overlapping_cycle_is_skipped(client):
    runner = CycleRunner()
    assert runner._lock.acquire(blocking=False)
    from app.database import SessionLocal

    try:
        with SessionLocal() as db:
            result = runner.run_once(db, MockExchange())
    finally:
        runner._lock.release()
    assert result["skipped"] == "overlap"


def test_venue_error_blocks_the_cycle(client, auth):
    from app.database import SessionLocal

    before = _paper_sol()
    with SessionLocal() as db:
        result = CycleRunner().run_once(db, DownExchange())
    assert result["halted"] == "exchange_unavailable"
    overview = client.get("/api/overview", headers=auth).json()
    assert "exchange_unavailable" in {event["code"] for event in overview["recent_risk_events"]}
    assert _paper_sol() == before


def test_abnormal_move_blocks_new_entries(client, auth, monkeypatch):
    from app.exchange import mock as mock_module

    monkeypatch.setattr("app.services.cycle.decide", lambda key, _candles, _reading: StrategyDecision(key, "BUY", "test"))
    monkeypatch.setitem(mock_module._MOCK_PRICES, "SOL", (Decimal("70.37"), Decimal("40"), Decimal("1800000")))
    response = client.post("/api/paper/cycle", headers=auth)
    assert response.status_code == 200, response.text
    sol = [row for row in response.json()["signals"] if row["product_id"] == "SOL-USD"]
    assert sol
    assert all(row["reason"] == "abnormal_market" and row["accepted_by_risk"] is False for row in sol)
    assert not any(fill["product_id"] == "SOL-USD" for fill in response.json()["fills"])


def test_confirm_refuses_view_only_transfer_and_unreconciled_books(client, auth):
    from app.api.deps import get_exchange

    selected = client.post(
        "/api/portfolios/select",
        headers=auth,
        json={"portfolio_uuid": EXPERIMENTAL_PORTFOLIO},
    )
    assert selected.status_code == 200, selected.text
    view_only = client.post(
        "/api/live/confirm",
        headers=auth,
        json={"portfolio_uuid": EXPERIMENTAL_PORTFOLIO, "acknowledge_capital": True, "acknowledge_risk": True},
    )
    assert view_only.status_code == 409
    assert view_only.json()["error"]["code"] == "missing_trade_permission"

    client.app.dependency_overrides[get_exchange] = lambda: _TransferPermissions()
    client.post("/api/portfolios/select", headers=auth, json={"portfolio_uuid": "portfolio-1"})
    transfer = client.post(
        "/api/live/confirm",
        headers=auth,
        json={"portfolio_uuid": "portfolio-1", "acknowledge_capital": True, "acknowledge_risk": True},
    )
    assert transfer.status_code == 409
    assert transfer.json()["error"]["code"] == "transfer_permission"

    venue = TradingMock()
    client.app.dependency_overrides[get_exchange] = lambda: venue
    client.post("/api/portfolios/select", headers=auth, json={"portfolio_uuid": EXPERIMENTAL_PORTFOLIO})
    unreconciled = client.post(
        "/api/live/confirm",
        headers=auth,
        json={"portfolio_uuid": EXPERIMENTAL_PORTFOLIO, "acknowledge_capital": True, "acknowledge_risk": True},
    )
    assert unreconciled.status_code == 409
    assert unreconciled.json()["error"]["code"] == "books_unreconciled"
    client.post("/api/portfolio/sync", headers=auth)
    confirmed = client.post(
        "/api/live/confirm",
        headers=auth,
        json={"portfolio_uuid": EXPERIMENTAL_PORTFOLIO, "acknowledge_capital": True, "acknowledge_risk": True},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["live_trading_enabled"] is True
    assert venue.place_calls == 0
    assert client.get("/health").json()["order_execution"] == "disabled"
    settings = client.get("/api/settings", headers=auth).json()
    assert settings["trading_mode"] == "live"
    blocked = client.put("/api/settings", headers=auth, json={"trading_mode": "paper"})
    assert blocked.status_code == 422
    client.app.dependency_overrides.clear()


def test_armed_worker_uses_the_live_cycle_and_leaves_the_paper_book(client, monkeypatch):
    venue = TradingMock()
    _arm(client)
    called = {"yes": False}

    def fake_cycle(_db, _exchange, _settings):
        called["yes"] = True
        return {"mode": "live", "halted": None, "placed": False, "signals": [], "fills": []}

    monkeypatch.setattr("app.services.scheduler.run_live_cycle", fake_cycle)
    from app.database import SessionLocal

    before = _paper_sol()
    with SessionLocal() as db:
        result = CycleRunner().run_once(db, venue)
    assert called["yes"] is True
    assert result["mode"] == "live"
    assert venue.place_calls == 0
    assert _paper_sol() == before


def _arm(client) -> None:
    del client
    from app.database import SessionLocal

    with SessionLocal() as db:
        row = db.get(ApplicationSetting, 1)
        row.trading_mode = "live"
        row.live_trading_enabled = True
        row.reconciliation_ok = True
        row.portfolio_uuid = EXPERIMENTAL_PORTFOLIO
        row.emergency_stop = False
        db.commit()


def _paper_sol() -> Decimal:
    from app.database import SessionLocal

    with SessionLocal() as db:
        row = db.get(PaperBalance, "SOL")
        return row.quantity


def _request(client_order_id: str = "live-test-1") -> OrderRequest:
    return OrderRequest(
        client_order_id=client_order_id,
        product_id="SOL-USD",
        side="BUY",
        portfolio_uuid=EXPERIMENTAL_PORTFOLIO,
        base_size=Decimal("0.01"),
        quote_size=Decimal("1"),
    )


class _FakeClient:
    def __init__(self) -> None:
        self.calls = []

    def preview_market_order(self, **kwargs):
        self.calls.append(("preview_market_order", (), kwargs))
        return {"quote_size": "1", "base_size": "0.01", "commission_total": "0.01", "errs": []}

    def market_order_buy(self, *args, **kwargs):
        self.calls.append(("market_order_buy", args, kwargs))
        return {"success_response": {"order_id": "ord-1", "product_id": "SOL-USD", "side": "BUY", "client_order_id": args[0]}}

    def cancel_orders(self, order_ids):
        self.calls.append(("cancel_orders", order_ids, {}))
        return {"results": [{"success": True, "order_id": order_ids[0]}]}


class _TransferPermissions(MockExchange):
    def get_key_permissions(self):
        return KeyPermissions(True, True, True, "portfolio-1", "DEFAULT")

    def list_portfolios(self):
        from app.exchange.types import PortfolioRef

        return (PortfolioRef("portfolio-1", "Scoped", "DEFAULT", False),)

    def get_portfolio_breakdown(self, portfolio_uuid):
        from app.exchange.types import PortfolioBreakdown, PortfolioRef

        return PortfolioBreakdown(
            portfolio=PortfolioRef("portfolio-1", "Scoped", "DEFAULT", False),
            balances=(BalanceLine("SOL", Decimal("1"), Decimal("1"), Decimal("0"), False),),
            reported_total_value=Decimal("70"),
            reported_total_currency="USD",
            used_float_fields=False,
        )

    def list_accounts(self, portfolio_uuid):
        return (BalanceLine("SOL", Decimal("1"), Decimal("1"), Decimal("0"), False),)

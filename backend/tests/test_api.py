from decimal import Decimal
from pathlib import Path

from app.exchange.types import BalanceLine, FeeSummary, KeyPermissions, Page, PortfolioBreakdown, PortfolioRef, Product


def test_health_is_public_and_live_trading_is_off(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["live_trading_enabled"] is False
    assert body["order_execution"] == "disabled"
    assert client.get("/ready").status_code == 200


def test_protected_routes_require_a_token(client):
    assert client.get("/api/overview").status_code == 401
    rejected = client.post("/api/auth/login", json={"password": "nope"})
    assert rejected.status_code == 401
    assert "nope" not in rejected.text
    assert "test-password" not in rejected.text


def test_paper_book_is_marked_on_startup(client, auth):
    body = client.get("/api/overview", headers=auth).json()
    assert body["mode"] == "paper"
    assert body["data_source"] == "mock"
    assert body["bot_status"] == "stopped"
    assert body["execution"]["enabled"] is False
    assert body["paper"]["starting_sol"] == "0.777"
    assert Decimal(body["paper"]["total_value"]) == Decimal("54.67749")
    assert Decimal(body["paper"]["net_return_pct"]) == Decimal("0")
    assert body["paper"]["daily_performance_pct"] is None
    assert body["exchange_snapshot"] is None
    assert body["last_cycle_at"] is None


def test_scanner_lists_mock_eligibility(client, auth):
    rows = {row["symbol"]: row for row in client.get("/api/market/products", headers=auth).json()["rows"]}
    assert rows["SOL"]["eligible"] is True
    assert rows["SOL"]["is_mock"] is True
    assert rows["ORCA"]["eligible"] is False
    assert "trading_disabled" in rows["ORCA"]["ineligibility_reasons"]
    assert rows["DRIFT"]["eligible"] is False
    assert rows["DRIFT"]["ineligibility_reasons"] == ["not_listed"]
    assert rows["SOL"]["score"] is None
    assert before_scan_has_no_score(rows)


def before_scan_has_no_score(rows: dict) -> bool:
    return all(row["score"] is None for row in rows.values())


def test_scan_ranks_liquid_markets_and_leaves_the_rest_unscored(client, auth):
    response = client.post("/api/market/scan", headers=auth)
    assert response.status_code == 200, response.text
    body = response.json()
    rows = {row["symbol"]: row for row in body["rows"]}
    assert body["score_timeframe"] == "ONE_HOUR"
    assert Decimal(body["weights"]["momentum"]) == Decimal("25")
    sol = rows["SOL"]
    assert sol["rsi"] is not None
    assert sol["momentum"] is not None
    assert sol["score"] is not None
    assert Decimal("0") <= Decimal(sol["score"]) <= Decimal("100")
    assert sol["signal"] in {"Avoid", "Monitor", "Potential", "Strong", "Very strong"}
    assert sol["rank"] >= 1
    assert rows["ORCA"]["eligible"] is False
    assert rows["ORCA"]["score"] is None
    assert rows["ORCA"]["status"] == "ineligible"
    assert rows["DRIFT"]["status"] == "ineligible"
    assert rows["KMNO"]["status"] == "thin_volume"
    assert rows["KMNO"]["score"] is None
    ranked = [row for row in body["rows"] if row["rank"] is not None]
    scores = [Decimal(row["score"]) for row in ranked]
    assert scores == sorted(scores, reverse=True)
    assert [row["rank"] for row in ranked] == list(range(1, len(ranked) + 1))


def test_sync_is_scoped_to_the_selected_portfolio(client, auth):
    unselected = client.post("/api/portfolio/sync", headers=auth)
    assert unselected.status_code == 409
    assert unselected.json()["error"]["code"] == "portfolio_not_selected"

    portfolios = client.get("/api/portfolios", headers=auth).json()["portfolios"]
    experimental = next(item for item in portfolios if item["name"] == "Experimental SOL")
    other = next(item for item in portfolios if item["name"] == "Other funds")

    assert client.post("/api/portfolios/select", headers=auth, json={"portfolio_uuid": experimental["uuid"]}).status_code == 200
    first = client.post("/api/portfolio/sync", headers=auth)
    assert first.status_code == 200, first.text
    assert first.json()["books_reconciled"] is True
    assert Decimal(first.json()["total_value"]) == Decimal("54.67749")

    assert client.post("/api/portfolios/select", headers=auth, json={"portfolio_uuid": other["uuid"]}).status_code == 200
    second = client.post("/api/portfolio/sync", headers=auth)
    assert second.status_code == 200, second.text
    overview = client.get("/api/overview", headers=auth).json()
    paper_assets = {item["asset"]: item["quantity"] for item in overview["paper"]["balances"]}
    exchange_assets = {item["asset"]: item["quantity"] for item in overview["exchange_snapshot"]["balances"]}
    assert paper_assets["SOL"] == "0.777"
    assert "SOL" not in exchange_assets
    assert exchange_assets["USDC"] == "25"
    assert overview["exchange_snapshot"]["usdc_peg_assumed"] is True
    assert Decimal(overview["paper"]["total_value"]) == Decimal("54.67749")


def test_unknown_portfolio_is_rejected(client, auth):
    response = client.post("/api/portfolios/select", headers=auth, json={"portfolio_uuid": "not-a-portfolio"})
    assert response.status_code == 404


def test_live_mode_cannot_be_enabled(client, auth):
    response = client.put("/api/settings", headers=auth, json={"trading_mode": "live", "live_trading_enabled": True})
    assert response.status_code == 422
    settings = client.get("/api/settings", headers=auth).json()
    assert settings["trading_mode"] == "paper"
    assert settings["live_trading_enabled"] is False
    assert settings["risk_profile"] == "aggressive"
    assert Decimal(settings["max_position_allocation_pct"]) == Decimal("50")


def test_risk_profile_update_is_stored(client, auth):
    response = client.put(
        "/api/settings",
        headers=auth,
        json={"risk_profile": "conservative", "stop_loss_pct": "4"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["risk_profile"] == "conservative"
    assert Decimal(body["max_position_allocation_pct"]) == Decimal("10")
    assert Decimal(body["stop_loss_pct"]) == Decimal("4")
    assert body["risk_parameters_match_profile"] is False
    assert body["strategies"][-1]["strategy_key"] == "ai_assisted"
    assert body["strategies"][-1]["enabled"] is False


def test_gemini_model_must_be_one_of_the_listed_models(client, auth):
    rejected = client.put("/api/settings", headers=auth, json={"gemini_model": "not-a-model"})
    assert rejected.status_code == 422
    updated = client.put("/api/settings", headers=auth, json={"gemini_model": "gemini-3.8-flash"})
    assert updated.status_code == 200, updated.text
    assert updated.json()["gemini_model"] == "gemini-3.8-flash"
    assert any(item["id"] == "gemini-3.5-flash-lite" for item in updated.json()["gemini_models"])


def test_emergency_stop_is_persisted(client, auth):
    response = client.put("/api/settings", headers=auth, json={"emergency_stop": True})
    assert response.status_code == 200
    overview = client.get("/api/overview", headers=auth).json()
    assert overview["emergency_stop"] is True
    assert overview["recent_risk_events"][0]["code"] == "emergency_stop"


def test_completed_candles_endpoint(client, auth):
    response = client.get("/api/exchange/candles/SOL-USD?granularity=ONE_HOUR&limit=5", headers=auth)
    assert response.status_code == 200, response.text
    candles = response.json()["candles"]
    assert len(candles) == 5
    assert all(candle["is_complete"] for candle in candles)
    assert response.json()["is_mock"] is True


def test_order_submission_stays_off_unless_the_process_allows_it():
    source = Path("app/exchange/coinbase.py").read_text()
    assert "market_order_buy" in source
    assert "preview_market_order" in source
    assert "cancel_orders" in source
    for banned in ("move_portfolio", "withdraw"):
        assert banned not in source
    factory = Path("app/exchange/factory.py").read_text()
    assert "orders_enabled=settings.coinbase_order_submission" in factory


class _TransferExchange:
    name = "mock"
    is_mock = True

    def get_key_permissions(self):
        return KeyPermissions(True, True, True, "portfolio-1", "DEFAULT")

    def list_portfolios(self):
        return (PortfolioRef("portfolio-1", "Scoped", "DEFAULT", False),)

    def get_portfolio_breakdown(self, portfolio_uuid):
        assert portfolio_uuid == "portfolio-1"
        return PortfolioBreakdown(
            portfolio=PortfolioRef("portfolio-1", "Scoped", "DEFAULT", False),
            balances=(BalanceLine("SOL", Decimal("1"), Decimal("1"), Decimal("0"), False),),
            reported_total_value=Decimal("70.37"),
            reported_total_currency="USD",
            used_float_fields=False,
        )

    def list_accounts(self, portfolio_uuid):
        return (BalanceLine("SOL", Decimal("2"), Decimal("2"), Decimal("0"), False),)

    def list_spot_products(self):
        return (
            Product(
                product_id="SOL-USD",
                base_currency="SOL",
                quote_currency="USD",
                base_name="Solana",
                price=Decimal("70.37"),
                price_change_24h_pct=Decimal("0"),
                volume_24h=Decimal("1"),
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
            ),
        )

    def get_fee_summary(self):
        return FeeSummary(Decimal("0.006"), Decimal("0.004"), "MOCK", True, "mock")

    def list_orders(self, portfolio_uuid, limit=50, cursor=None):
        return Page((), None, False)

    def list_fills(self, portfolio_uuid, limit=50, cursor=None):
        return Page((), None, False)


def test_transfer_permission_and_mismatch_are_recorded(client, auth):
    from app.api.deps import get_exchange

    client.app.dependency_overrides[get_exchange] = lambda: _TransferExchange()
    listed = client.get("/api/portfolios", headers=auth)
    assert listed.status_code == 200
    assert listed.json()["permissions"]["can_transfer"] is True
    client.post("/api/portfolios/select", headers=auth, json={"portfolio_uuid": "portfolio-1"})
    synced = client.post("/api/portfolio/sync", headers=auth)
    assert synced.status_code == 200, synced.text
    assert synced.json()["books_reconciled"] is False
    assert any("transfer" in warning.lower() for warning in synced.json()["warnings"])
    overview = client.get("/api/overview", headers=auth).json()
    codes = {event["code"] for event in overview["recent_risk_events"]}
    assert "transfer_permission" in codes
    assert "portfolio_unreconciled" in codes
    assert overview["execution"]["enabled"] is False
    client.app.dependency_overrides.clear()

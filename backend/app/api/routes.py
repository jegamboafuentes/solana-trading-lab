"""HTTP routes for the Phase 1 lab."""

import re
from decimal import Decimal

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import Admin, AppSettings, DbSession, Venue
from app.domain.constants import CANDLE_LIMIT_MAX, GEMINI_MODELS, GRANULARITY_SECONDS
from app.domain.money import money_str
from app.domain.time import ensure_utc
from app.models import StrategyConfiguration
from app.schemas.settings import LiveConfirmRequest, LoginRequest, PortfolioSelectRequest, SettingsUpdate
from app.security.sessions import issue_token
from app.services.errors import AppError
from app.services.market import fetch_completed_candles
from app.services.overview import build_overview
from app.services.backtest import latest_backtest, run_backtest
from app.services.cycle import list_history, list_positions, run_paper_cycle
from app.services.execution import confirm_live, review_markets
from app.services.intelligence import intelligence_payload, model_client
from app.services.scan import run_scan, scanner_payload
from app.services.portfolio import list_visible_portfolios, refresh_and_mark, require_settings, select_portfolio, sync_portfolio
from app.services.records import write_audit
from app.services.settings import profile_matches, update_settings
from app.api.deps import passwords_match

router = APIRouter()
_PRODUCT_ID = re.compile(r"^[A-Z0-9]{1,16}-[A-Z0-9]{1,16}$")


@router.get("/health")
def health(settings: AppSettings) -> dict:
    return {
        "status": "ok",
        "service": "solana-trading-lab",
        "live_trading_enabled": False,
        "order_execution": "disabled",
        "uses_mock_exchange": settings.uses_mock_exchange,
    }


@router.get("/ready")
def ready(db: DbSession) -> dict:
    db.execute(select(1))
    return {"status": "ready"}


@router.post("/api/auth/login")
def login(body: LoginRequest, db: DbSession, settings: AppSettings) -> dict:
    if not settings.dashboard_admin_password or not settings.dashboard_session_secret:
        raise AppError(
            "auth_not_configured",
            "Set DASHBOARD_ADMIN_PASSWORD and DASHBOARD_SESSION_SECRET.",
            503,
        )
    if not passwords_match(body.password, settings.dashboard_admin_password):
        write_audit(db, "login_failed", {}, actor="anonymous")
        db.commit()
        raise AppError("invalid_credentials", "Invalid password.", 401)
    write_audit(db, "login_succeeded", {}, actor="admin")
    db.commit()
    return {
        "token_type": "bearer",
        "token": issue_token(settings.dashboard_session_secret, settings.session_ttl_hours),
        "expires_in_hours": settings.session_ttl_hours,
    }


@router.get("/api/overview")
def overview(_admin: Admin, db: DbSession) -> dict:
    return build_overview(db)


@router.get("/api/settings")
def get_settings_view(_admin: Admin, db: DbSession) -> dict:
    row = require_settings(db)
    strategies = db.scalars(select(StrategyConfiguration).order_by(StrategyConfiguration.id)).all()
    return _settings_payload(row, strategies)


@router.put("/api/settings")
def put_settings(body: SettingsUpdate, _admin: Admin, db: DbSession) -> dict:
    row = update_settings(db, body)
    strategies = db.scalars(select(StrategyConfiguration).order_by(StrategyConfiguration.id)).all()
    return _settings_payload(row, strategies)


@router.get("/api/portfolios")
def get_portfolios(_admin: Admin, db: DbSession, exchange: Venue, settings: AppSettings) -> dict:
    portfolios, permissions, locked = list_visible_portfolios(exchange, settings.coinbase_portfolio_uuid)
    row = require_settings(db)
    warning = None
    if permissions.can_transfer:
        warning = (
            "This API key includes transfer permission. Remove it before any later live-trading work."
        )
    return {
        "data_source": "mock" if exchange.is_mock else "coinbase",
        "is_mock": exchange.is_mock,
        "locked_portfolio_uuid": locked,
        "selected_portfolio_uuid": row.portfolio_uuid,
        "warning": warning,
        "permissions": {
            "can_view": permissions.can_view,
            "can_trade": permissions.can_trade,
            "can_transfer": permissions.can_transfer,
            "portfolio_scoped": bool(permissions.portfolio_uuid),
        },
        "portfolios": [
            {"uuid": item.uuid, "name": item.name, "type": item.portfolio_type}
            for item in portfolios
        ],
    }


@router.post("/api/portfolios/select")
def post_select(body: PortfolioSelectRequest, _admin: Admin, db: DbSession, exchange: Venue, settings: AppSettings) -> dict:
    select_portfolio(db, exchange, settings, body.portfolio_uuid)
    return {"portfolio_uuid": body.portfolio_uuid}


@router.post("/api/portfolio/sync")
def post_sync(_admin: Admin, db: DbSession, exchange: Venue, settings: AppSettings) -> dict:
    result = sync_portfolio(db, exchange, settings)
    return {
        "warnings": result["warnings"],
        "books_reconciled": result["books_reconciled"],
        "float_fields_used": result["float_fields_used"],
        "portfolio_uuid": result["portfolio_uuid"],
        "portfolio_name": result["portfolio_name"],
        "total_value": money_str(result["total_value"]),
    }


@router.post("/api/market/refresh")
def post_refresh(_admin: Admin, db: DbSession, exchange: Venue) -> dict:
    refresh_and_mark(db, exchange)
    return {"status": "refreshed", "data_source": "mock" if exchange.is_mock else "coinbase"}


@router.get("/api/market/products")
def get_market_products(_admin: Admin, db: DbSession) -> dict:
    row = require_settings(db)
    return scanner_payload(db, list(row.token_whitelist))


@router.post("/api/backtest")
def post_backtest(_admin: Admin, db: DbSession, exchange: Venue) -> dict:
    payload = run_backtest(db, exchange)
    db.commit()
    return payload


@router.get("/api/backtest")
def get_backtest(_admin: Admin, db: DbSession) -> dict:
    return latest_backtest(db)


@router.post("/api/live/confirm")
def post_live_confirm(body: LiveConfirmRequest, _admin: Admin, db: DbSession, exchange: Venue, settings: AppSettings) -> dict:
    return confirm_live(
        db,
        exchange,
        settings,
        body.portfolio_uuid,
        body.acknowledge_capital,
        body.acknowledge_risk,
    )


@router.get("/api/intelligence")
def get_intelligence(_admin: Admin, db: DbSession) -> dict:
    return intelligence_payload(db)


@router.post("/api/intelligence/run")
def post_intelligence(_admin: Admin, db: DbSession, exchange: Venue) -> dict:
    row = require_settings(db)
    if not row.ai_enabled or model_client() is None:
        raise AppError(
            "ai_disabled",
            "Enable AI assisted and set GEMINI_API_KEY. The model stays off and cannot send an order.",
            409,
        )
    payload = review_markets(db, exchange) if row.trading_mode == "live" else run_paper_cycle(db, exchange)
    db.commit()
    return {"cycle": payload, "intelligence": intelligence_payload(db)}


@router.post("/api/paper/cycle")
def post_paper_cycle(_admin: Admin, db: DbSession, exchange: Venue) -> dict:
    payload = run_paper_cycle(db, exchange)
    db.commit()
    return payload


@router.get("/api/positions")
def get_positions(_admin: Admin, db: DbSession) -> dict:
    return {"positions": list_positions(db)}


@router.get("/api/paper/history")
def get_paper_history(_admin: Admin, db: DbSession) -> dict:
    return list_history(db)


@router.post("/api/market/scan")
def post_market_scan(_admin: Admin, db: DbSession, exchange: Venue) -> dict:
    row = require_settings(db)
    payload = run_scan(db, exchange, list(row.token_whitelist))
    db.commit()
    return payload


@router.get("/api/exchange/fees")
def get_fees(_admin: Admin, exchange: Venue) -> dict:
    fees = exchange.get_fee_summary()
    return {
        "taker_fee_rate": money_str(fees.taker_fee_rate),
        "maker_fee_rate": money_str(fees.maker_fee_rate),
        "pricing_tier": fees.pricing_tier,
        "is_mock": fees.is_mock,
        "note": fees.note,
    }


@router.get("/api/exchange/orders")
def get_orders(
    _admin: Admin,
    db: DbSession,
    exchange: Venue,
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = None,
) -> dict:
    portfolio_uuid = _selected_portfolio(db)
    page = exchange.list_orders(portfolio_uuid, limit=limit, cursor=cursor)
    return {
        "portfolio_uuid": portfolio_uuid,
        "has_next": page.has_next,
        "cursor": page.cursor,
        "orders": [
            {
                "order_id": item.order_id,
                "product_id": item.product_id,
                "side": item.side,
                "status": item.status,
                "client_order_id": item.client_order_id,
                "filled_size": money_str(item.filled_size),
                "average_filled_price": money_str(item.average_filled_price),
            }
            for item in page.items
        ],
    }


@router.get("/api/exchange/fills")
def get_fills(
    _admin: Admin,
    db: DbSession,
    exchange: Venue,
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = None,
) -> dict:
    portfolio_uuid = _selected_portfolio(db)
    page = exchange.list_fills(portfolio_uuid, limit=limit, cursor=cursor)
    return {
        "portfolio_uuid": portfolio_uuid,
        "has_next": page.has_next,
        "cursor": page.cursor,
        "fills": [
            {
                "entry_id": item.entry_id,
                "trade_id": item.trade_id,
                "order_id": item.order_id,
                "product_id": item.product_id,
                "side": item.side,
                "price": money_str(item.price),
                "size": money_str(item.size),
                "commission": money_str(item.commission),
                "liquidity_indicator": item.liquidity_indicator,
                "trade_time": ensure_utc(item.trade_time).isoformat(),
            }
            for item in page.items
        ],
    }


@router.get("/api/exchange/book/{product_id}")
def get_book(_admin: Admin, exchange: Venue, product_id: str, limit: int = Query(default=10, ge=1, le=50)) -> dict:
    _check_product_id(product_id)
    book = exchange.get_product_book(product_id, limit=limit)
    return {
        "product_id": book.product_id,
        "is_mock": exchange.is_mock,
        "spread_bps": money_str(book.spread_bps),
        "spread_absolute": money_str(book.spread_absolute),
        "time": ensure_utc(book.time).isoformat() if book.time else None,
        "bids": [{"price": money_str(level.price), "size": money_str(level.size)} for level in book.bids],
        "asks": [{"price": money_str(level.price), "size": money_str(level.size)} for level in book.asks],
    }


@router.get("/api/exchange/candles/{product_id}")
def get_candles(
    _admin: Admin,
    db: DbSession,
    exchange: Venue,
    product_id: str,
    granularity: str = "ONE_HOUR",
    limit: int = Query(default=100, ge=1, le=CANDLE_LIMIT_MAX),
) -> dict:
    _check_product_id(product_id)
    if granularity not in GRANULARITY_SECONDS:
        raise AppError("invalid_granularity", "Use an official Advanced Trade candle granularity.", 422)
    stored = fetch_completed_candles(db, exchange, product_id, granularity, limit)
    db.commit()
    return {
        "product_id": product_id,
        "granularity": granularity,
        "is_mock": exchange.is_mock,
        "candles": [
            {
                "open_time": ensure_utc(candle.open_time).isoformat(),
                "open": money_str(candle.open),
                "high": money_str(candle.high),
                "low": money_str(candle.low),
                "close": money_str(candle.close),
                "volume": money_str(candle.volume),
                "is_complete": candle.is_complete,
            }
            for candle in stored
        ],
    }


def _selected_portfolio(db: DbSession) -> str:
    row = require_settings(db)
    if not row.portfolio_uuid:
        raise AppError("portfolio_not_selected", "Select the trading portfolio before reading its orders.", 409)
    return row.portfolio_uuid


def _check_product_id(product_id: str) -> None:
    if not _PRODUCT_ID.match(product_id):
        raise AppError("invalid_product", "Product id must look like SOL-USD.", 422)


def _settings_payload(row, strategies) -> dict:
    def dec(value: Decimal) -> str:
        return money_str(value) or "0"

    return {
        "trading_mode": row.trading_mode,
        "live_trading_enabled": row.live_trading_enabled,
        "live_activation": (
            "Live orders are on for the confirmed portfolio. The worker can send Coinbase orders."
            if row.trading_mode == "live" and row.live_trading_enabled
            else (
                "Live orders stay off until an administrator confirms the portfolio, capital, and risk limits, "
                "and this process is allowed to submit orders."
            )
        ),
        "emergency_stop": row.emergency_stop,
        "bot_status": row.bot_status,
        "risk_profile": row.risk_profile,
        "risk_parameters_match_profile": profile_matches(row),
        "trading_interval_seconds": row.trading_interval_seconds,
        "trade_cooldown_seconds": row.trade_cooldown_seconds,
        "max_capital_allocation_pct": dec(row.max_capital_allocation_pct),
        "max_position_allocation_pct": dec(row.max_position_allocation_pct),
        "stop_loss_pct": dec(row.stop_loss_pct),
        "take_profit_pct": dec(row.take_profit_pct),
        "max_open_positions": row.max_open_positions,
        "max_daily_loss_pct": dec(row.max_daily_loss_pct),
        "max_drawdown_pct": dec(row.max_drawdown_pct),
        "token_whitelist": list(row.token_whitelist),
        "ai_enabled": row.ai_enabled,
        "gemini_model": row.gemini_model,
        "gemini_models": [{"id": model_id, "label": label} for model_id, label in GEMINI_MODELS],
        "portfolio_uuid": row.portfolio_uuid,
        "portfolio_name": row.portfolio_name,
        "quote_currency": row.quote_currency,
        "data_source": "mock" if row.data_source == "mock" else "coinbase",
        "strategies": [
            {"strategy_key": item.strategy_key, "display_name": item.display_name, "enabled": item.enabled}
            for item in strategies
        ],
    }

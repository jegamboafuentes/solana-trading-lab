"""First-run seed. Paper inventory is created once and never reset."""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.domain.constants import (
    DEFAULT_GEMINI_MODEL,
    GEMINI_MODEL_IDS,
    DEFAULT_INTERVAL_SECONDS,
    DEFAULT_MAX_CAPITAL_ALLOCATION_PCT,
    DEFAULT_RISK_PROFILE,
    DEFAULT_TRADE_COOLDOWN_SECONDS,
    DEFAULT_WHITELIST,
    RISK_PROFILES,
    STRATEGY_SEEDS,
)
from app.domain.time import utcnow
from app.exchange.mock import MockExchange
from app.models import ApplicationSetting, MarketSnapshot, PaperBalance, StrategyConfiguration
from app.services.market import latest_prices, refresh_market
from app.services.portfolio import _assign_missing_entries, _mark_paper


def seed(db: Session, settings: Settings) -> None:
    now = utcnow()
    profile = RISK_PROFILES[DEFAULT_RISK_PROFILE]
    row = db.get(ApplicationSetting, 1)
    if row is None:
        row = ApplicationSetting(
            id=1,
            trading_mode="paper",
            live_trading_enabled=False,
            emergency_stop=False,
            bot_status="stopped",
            risk_profile=DEFAULT_RISK_PROFILE,
            trading_interval_seconds=DEFAULT_INTERVAL_SECONDS,
            trade_cooldown_seconds=DEFAULT_TRADE_COOLDOWN_SECONDS,
            max_capital_allocation_pct=DEFAULT_MAX_CAPITAL_ALLOCATION_PCT,
            max_position_allocation_pct=Decimal(profile["max_position_allocation_pct"]),
            stop_loss_pct=Decimal(profile["stop_loss_pct"]),
            take_profit_pct=Decimal(profile["take_profit_pct"]),
            max_open_positions=int(profile["max_open_positions"]),
            max_daily_loss_pct=Decimal(profile["max_daily_loss_pct"]),
            max_drawdown_pct=Decimal(profile["max_drawdown_pct"]),
            token_whitelist=list(DEFAULT_WHITELIST),
            ai_enabled=False,
            gemini_model=settings.gemini_model if settings.gemini_model in GEMINI_MODEL_IDS else DEFAULT_GEMINI_MODEL,
            quote_currency="USD",
            paper_starting_sol=settings.paper_starting_sol,
            paper_realized_pnl_usd=Decimal("0"),
            paper_fees_usd=Decimal("0"),
            infrastructure_cost_usd=Decimal("0"),
            ai_cost_usd=Decimal("0"),
            data_source="mock" if settings.uses_mock_exchange else "coinbase_advanced_trade",
            created_at=now,
            updated_at=now,
        )
        db.add(row)
    else:
        row.data_source = "mock" if settings.uses_mock_exchange else "coinbase_advanced_trade"
        row.updated_at = now
    _ensure_balance(db, "USD", Decimal("0"), now)
    _ensure_balance(db, "SOL", settings.paper_starting_sol, now)
    for key, name, enabled in STRATEGY_SEEDS:
        existing = db.scalar(select(StrategyConfiguration).where(StrategyConfiguration.strategy_key == key))
        if existing is None:
            db.add(
                StrategyConfiguration(
                    strategy_key=key,
                    display_name=name,
                    enabled=enabled,
                    parameters={},
                    created_at=now,
                    updated_at=now,
                )
            )
    db.flush()
    if settings.uses_mock_exchange and db.scalar(select(MarketSnapshot.id).limit(1)) is None:
        refresh_market(db, MockExchange(), list(row.token_whitelist))
        db.flush()
        prices = latest_prices(db)
        # Commit through the caller. mark_paper_from_prices commits, so inline the mark via a flush-friendly path.
        _assign_missing_entries(db, prices)
        _mark_paper(db, row, prices, True, now)


def _ensure_balance(db: Session, asset: str, quantity: Decimal, now) -> None:
    if db.get(PaperBalance, asset) is None:
        db.add(
            PaperBalance(
                asset=asset,
                quantity=quantity,
                average_entry_price=None,
                created_at=now,
                updated_at=now,
            )
        )

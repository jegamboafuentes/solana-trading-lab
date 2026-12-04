"""ORM models.

Phase 1 writes settings, strategies, paper balances, assets, market snapshots,
candles, portfolio snapshots, risk events, and audit logs. The remaining tables
exist so later phases migrate data instead of inventing a second schema.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.money import Money

DECIMAL = Money()


class ApplicationSetting(Base):
    __tablename__ = "application_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trading_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    live_trading_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    emergency_stop: Mapped[bool] = mapped_column(Boolean, nullable=False)
    bot_status: Mapped[str] = mapped_column(String(32), nullable=False)
    risk_profile: Mapped[str] = mapped_column(String(32), nullable=False)
    trading_interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    trade_cooldown_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    max_capital_allocation_pct: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    max_position_allocation_pct: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    stop_loss_pct: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    take_profit_pct: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    max_open_positions: Mapped[int] = mapped_column(Integer, nullable=False)
    max_daily_loss_pct: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    max_drawdown_pct: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    token_whitelist: Mapped[list] = mapped_column(JSON, nullable=False)
    ai_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    gemini_model: Mapped[str] = mapped_column(String(64), nullable=False, default="gemini-3.5-flash-lite")
    portfolio_uuid: Mapped[str | None] = mapped_column(String(64))
    portfolio_name: Mapped[str | None] = mapped_column(String(128))
    quote_currency: Mapped[str] = mapped_column(String(16), nullable=False)
    paper_starting_sol: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    paper_starting_capital_usd: Mapped[Decimal | None] = mapped_column(DECIMAL)
    paper_realized_pnl_usd: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    paper_fees_usd: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    infrastructure_cost_usd: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    ai_cost_usd: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    reconciliation_ok: Mapped[bool | None] = mapped_column(Boolean)
    data_source: Mapped[str] = mapped_column(String(16), nullable=False)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_mark_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_cycle_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class StrategyConfiguration(Base):
    __tablename__ = "strategy_configurations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    strategy_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    parameters: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PaperBalance(Base):
    __tablename__ = "paper_balances"

    asset: Mapped[str] = mapped_column(String(32), primary_key=True)
    quantity: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    average_entry_price: Mapped[Decimal | None] = mapped_column(DECIMAL)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Asset(Base):
    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    product_id: Mapped[str | None] = mapped_column(String(64))
    quote_currency: Mapped[str | None] = mapped_column(String(16))
    product_type: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str | None] = mapped_column(String(32))
    is_cash: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_whitelist: Mapped[bool] = mapped_column(Boolean, nullable=False)
    eligible: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ineligibility_reasons: Mapped[list] = mapped_column(JSON, nullable=False)
    trading_disabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    limit_only: Mapped[bool] = mapped_column(Boolean, nullable=False)
    base_increment: Mapped[Decimal | None] = mapped_column(DECIMAL)
    quote_increment: Mapped[Decimal | None] = mapped_column(DECIMAL)
    base_min_size: Mapped[Decimal | None] = mapped_column(DECIMAL)
    quote_min_size: Mapped[Decimal | None] = mapped_column(DECIMAL)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    is_mock: Mapped[bool] = mapped_column(Boolean, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MarketSnapshot(Base):
    __tablename__ = "market_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"))
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    product_id: Mapped[str | None] = mapped_column(String(64))
    price: Mapped[Decimal | None] = mapped_column(DECIMAL)
    bid: Mapped[Decimal | None] = mapped_column(DECIMAL)
    ask: Mapped[Decimal | None] = mapped_column(DECIMAL)
    spread_absolute: Mapped[Decimal | None] = mapped_column(DECIMAL)
    spread_bps: Mapped[Decimal | None] = mapped_column(DECIMAL)
    volume_24h: Mapped[Decimal | None] = mapped_column(DECIMAL)
    price_change_24h_pct: Mapped[Decimal | None] = mapped_column(DECIMAL)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    is_mock: Mapped[bool] = mapped_column(Boolean, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class OhlcvCandle(Base):
    __tablename__ = "ohlcv_candles"
    __table_args__ = (UniqueConstraint("product_id", "granularity", "open_time", name="uq_candle"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[str] = mapped_column(String(64), nullable=False)
    granularity: Mapped[str] = mapped_column(String(32), nullable=False)
    open_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    open: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    high: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    low: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    close: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    volume: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    is_complete: Mapped[bool] = mapped_column(Boolean, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)


class TechnicalIndicator(Base):
    __tablename__ = "technical_indicators"
    __table_args__ = (
        UniqueConstraint("product_id", "timeframe", "candle_open_time", name="uq_indicator"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[str] = mapped_column(String(64), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(32), nullable=False)
    candle_open_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    rsi_14: Mapped[Decimal | None] = mapped_column(DECIMAL)
    ema_9: Mapped[Decimal | None] = mapped_column(DECIMAL)
    ema_21: Mapped[Decimal | None] = mapped_column(DECIMAL)
    ema_50: Mapped[Decimal | None] = mapped_column(DECIMAL)
    ema_200: Mapped[Decimal | None] = mapped_column(DECIMAL)
    macd: Mapped[Decimal | None] = mapped_column(DECIMAL)
    macd_signal: Mapped[Decimal | None] = mapped_column(DECIMAL)
    macd_hist: Mapped[Decimal | None] = mapped_column(DECIMAL)
    bb_upper: Mapped[Decimal | None] = mapped_column(DECIMAL)
    bb_middle: Mapped[Decimal | None] = mapped_column(DECIMAL)
    bb_lower: Mapped[Decimal | None] = mapped_column(DECIMAL)
    atr_14: Mapped[Decimal | None] = mapped_column(DECIMAL)
    relative_volume: Mapped[Decimal | None] = mapped_column(DECIMAL)
    roc: Mapped[Decimal | None] = mapped_column(DECIMAL)
    support: Mapped[Decimal | None] = mapped_column(DECIMAL)
    resistance: Mapped[Decimal | None] = mapped_column(DECIMAL)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TradingSignal(Base):
    __tablename__ = "trading_signals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[str] = mapped_column(String(64), nullable=False)
    strategy_key: Mapped[str] = mapped_column(String(64), nullable=False)
    signal: Mapped[str] = mapped_column(String(16), nullable=False)
    score: Mapped[Decimal | None] = mapped_column(DECIMAL)
    confidence: Mapped[Decimal | None] = mapped_column(DECIMAL)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    accepted_by_risk: Mapped[bool | None] = mapped_column(Boolean)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_order_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    exchange_order_id: Mapped[str | None] = mapped_column(String(64))
    product_id: Mapped[str] = mapped_column(String(64), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    order_type: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    requested_quantity: Mapped[Decimal | None] = mapped_column(DECIMAL)
    requested_quote: Mapped[Decimal | None] = mapped_column(DECIMAL)
    limit_price: Mapped[Decimal | None] = mapped_column(DECIMAL)
    filled_quantity: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    average_fill_price: Mapped[Decimal | None] = mapped_column(DECIMAL)
    fee: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    strategy_key: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Trade(Base):
    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"))
    exchange_trade_id: Mapped[str | None] = mapped_column(String(64))
    product_id: Mapped[str] = mapped_column(String(64), nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    price: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    fee: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    realized_pnl: Mapped[Decimal | None] = mapped_column(DECIMAL)
    strategy_key: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Position(Base):
    """An open paper or live spot position.

    stop_loss_price and take_profit_price are instructions. They are not
    guaranteed execution prices.
    """

    __tablename__ = "positions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    entry_price: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    stop_loss_price: Mapped[Decimal | None] = mapped_column(DECIMAL)
    take_profit_price: Mapped[Decimal | None] = mapped_column(DECIMAL)
    strategy_key: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PortfolioSnapshot(Base):
    __tablename__ = "portfolio_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    portfolio_uuid: Mapped[str | None] = mapped_column(String(64))
    portfolio_name: Mapped[str | None] = mapped_column(String(128))
    quote_currency: Mapped[str] = mapped_column(String(16), nullable=False)
    total_value: Mapped[Decimal | None] = mapped_column(DECIMAL)
    cash_value: Mapped[Decimal | None] = mapped_column(DECIMAL)
    invested_value: Mapped[Decimal | None] = mapped_column(DECIMAL)
    unrealized_pnl: Mapped[Decimal | None] = mapped_column(DECIMAL)
    realized_pnl: Mapped[Decimal | None] = mapped_column(DECIMAL)
    fees_total: Mapped[Decimal | None] = mapped_column(DECIMAL)
    net_return_pct: Mapped[Decimal | None] = mapped_column(DECIMAL)
    reported_total_value: Mapped[Decimal | None] = mapped_column(DECIMAL)
    books_reconciled: Mapped[bool | None] = mapped_column(Boolean)
    float_fields_used: Mapped[bool] = mapped_column(Boolean, nullable=False)
    usdc_peg_assumed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_mock: Mapped[bool] = mapped_column(Boolean, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)

    balances: Mapped[list["PortfolioBalance"]] = relationship(
        back_populates="snapshot",
        cascade="all, delete-orphan",
    )


class PortfolioBalance(Base):
    __tablename__ = "portfolio_balances"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(ForeignKey("portfolio_snapshots.id", ondelete="CASCADE"), nullable=False)
    asset: Mapped[str] = mapped_column(String(32), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    available: Mapped[Decimal | None] = mapped_column(DECIMAL)
    hold: Mapped[Decimal | None] = mapped_column(DECIMAL)
    price: Mapped[Decimal | None] = mapped_column(DECIMAL)
    market_value: Mapped[Decimal | None] = mapped_column(DECIMAL)
    is_cash: Mapped[bool] = mapped_column(Boolean, nullable=False)
    average_entry_price: Mapped[Decimal | None] = mapped_column(DECIMAL)

    snapshot: Mapped[PortfolioSnapshot] = relationship(back_populates="balances")


class AiAnalysis(Base):
    __tablename__ = "ai_analyses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    asset: Mapped[str] = mapped_column(String(32), nullable=False)
    signal: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[Decimal | None] = mapped_column(DECIMAL)
    sentiment: Mapped[str | None] = mapped_column(String(64))
    reasoning: Mapped[str] = mapped_column(Text, nullable=False)
    risks: Mapped[list] = mapped_column(JSON, nullable=False)
    suggested_entry: Mapped[Decimal | None] = mapped_column(DECIMAL)
    suggested_take_profit: Mapped[Decimal | None] = mapped_column(DECIMAL)
    suggested_stop_loss: Mapped[Decimal | None] = mapped_column(DECIMAL)
    risk_engine_decision: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BotExecutionLog(Base):
    __tablename__ = "bot_execution_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    summary: Mapped[dict] = mapped_column(JSON, nullable=False)


class RiskEvent(Base):
    __tablename__ = "risk_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class BacktestResult(Base):
    __tablename__ = "backtest_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    strategy_key: Mapped[str] = mapped_column(String(64), nullable=False)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    starting_capital: Mapped[Decimal] = mapped_column(DECIMAL, nullable=False)
    ending_capital: Mapped[Decimal | None] = mapped_column(DECIMAL)
    metrics: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

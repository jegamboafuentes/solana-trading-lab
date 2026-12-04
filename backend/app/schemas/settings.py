"""Settings request model. Live-trading fields are rejected by extra=forbid."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    risk_profile: Literal["conservative", "balanced", "aggressive"] | None = None
    trading_interval_seconds: int | None = Field(default=None, ge=60, le=86_400)
    trade_cooldown_seconds: int | None = Field(default=None, ge=0, le=86_400)
    emergency_stop: bool | None = None
    max_capital_allocation_pct: Decimal | None = None
    max_position_allocation_pct: Decimal | None = None
    stop_loss_pct: Decimal | None = None
    take_profit_pct: Decimal | None = None
    max_open_positions: int | None = Field(default=None, ge=1, le=10)
    max_daily_loss_pct: Decimal | None = None
    max_drawdown_pct: Decimal | None = None
    token_whitelist: list[str] | None = None
    strategies: dict[str, bool] | None = None
    gemini_model: str | None = Field(default=None, max_length=64)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=256)


class LiveConfirmRequest(BaseModel):
    """Separate from settings. A settings update cannot turn live trading on."""

    model_config = ConfigDict(extra="forbid")

    portfolio_uuid: str = Field(min_length=1, max_length=64)
    acknowledge_capital: bool
    acknowledge_risk: bool


class PortfolioSelectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    portfolio_uuid: str = Field(min_length=1, max_length=64)

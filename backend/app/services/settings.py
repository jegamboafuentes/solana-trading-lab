"""Settings updates. Live trading fields are not accepted."""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.constants import GEMINI_MODEL_IDS, RISK_PROFILES
from app.domain.time import utcnow
from app.models import ApplicationSetting, StrategyConfiguration
from app.services.errors import AppError
from app.services.portfolio import require_settings
from app.services.records import write_audit, write_risk
from app.schemas.settings import SettingsUpdate


def update_settings(db: Session, payload: SettingsUpdate) -> ApplicationSetting:
    row = require_settings(db)
    if payload.risk_profile is not None:
        _apply_profile(row, payload.risk_profile)
    _apply_overrides(row, payload)
    if payload.token_whitelist is not None:
        row.token_whitelist = _normalize_symbols(payload.token_whitelist)
    if payload.strategies is not None:
        _set_strategies(db, row, payload.strategies)
    if payload.gemini_model is not None:
        if payload.gemini_model not in GEMINI_MODEL_IDS:
            raise AppError("invalid_setting", "Choose a Gemini model from the list.", 422)
        row.gemini_model = payload.gemini_model
    if payload.emergency_stop is not None and payload.emergency_stop != row.emergency_stop:
        row.emergency_stop = payload.emergency_stop
        if payload.emergency_stop:
            write_risk(db, "critical", "emergency_stop", "Emergency stop was turned on.", {})
        write_audit(db, "emergency_stop_changed", {"enabled": payload.emergency_stop})
    row.updated_at = utcnow()
    write_audit(db, "settings_updated", {"risk_profile": row.risk_profile, "emergency_stop": row.emergency_stop})
    db.commit()
    db.refresh(row)
    return row


def profile_matches(row: ApplicationSetting) -> bool:
    expected = RISK_PROFILES[row.risk_profile]
    for key, value in expected.items():
        current = getattr(row, key)
        if isinstance(value, Decimal):
            if Decimal(current) != value:
                return False
        elif int(current) != int(value):
            return False
    return True


def _apply_profile(row: ApplicationSetting, name: str) -> None:
    row.risk_profile = name
    for key, value in RISK_PROFILES[name].items():
        setattr(row, key, value)


def _apply_overrides(row: ApplicationSetting, payload: SettingsUpdate) -> None:
    if payload.trading_interval_seconds is not None:
        row.trading_interval_seconds = payload.trading_interval_seconds
    if payload.trade_cooldown_seconds is not None:
        row.trade_cooldown_seconds = payload.trade_cooldown_seconds
    if payload.max_open_positions is not None:
        row.max_open_positions = payload.max_open_positions
    percent_fields = {
        "max_capital_allocation_pct": payload.max_capital_allocation_pct,
        "max_position_allocation_pct": payload.max_position_allocation_pct,
        "stop_loss_pct": payload.stop_loss_pct,
        "take_profit_pct": payload.take_profit_pct,
        "max_daily_loss_pct": payload.max_daily_loss_pct,
        "max_drawdown_pct": payload.max_drawdown_pct,
    }
    for key, value in percent_fields.items():
        if value is None:
            continue
        _validate_percent(key, value)
        setattr(row, key, value)


def _validate_percent(key: str, value: Decimal) -> None:
    if value < 0 or value > 100:
        raise AppError("invalid_setting", f"{key} must be between 0 and 100.", 422)
    if key in {"stop_loss_pct", "take_profit_pct"} and value <= 0:
        raise AppError("invalid_setting", f"{key} must be greater than 0.", 422)


def _normalize_symbols(symbols: list[str]) -> list[str]:
    cleaned: list[str] = []
    for symbol in symbols:
        item = symbol.strip().upper()
        if not item:
            continue
        if not item.isalnum() or not 2 <= len(item) <= 12:
            raise AppError("invalid_symbol", f"{item} is not a usable asset symbol.", 422)
        if item not in cleaned:
            cleaned.append(item)
    return cleaned


def _set_strategies(db: Session, row: ApplicationSetting, strategies: dict[str, bool]) -> None:
    known = {
        item.strategy_key: item
        for item in db.scalars(select(StrategyConfiguration)).all()
    }
    for key, enabled in strategies.items():
        config = known.get(key)
        if config is None:
            raise AppError("unknown_strategy", f"Unknown strategy {key}.", 422)
        config.enabled = enabled
        config.updated_at = utcnow()
        if key == "ai_assisted":
            row.ai_enabled = enabled

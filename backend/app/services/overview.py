"""Read model for the overview page."""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.domain.money import money_str
from app.domain.time import ensure_utc, utcnow
from app.domain.valuation import max_drawdown_ratio
from app.models import PortfolioSnapshot, RiskEvent
from app.services.portfolio import require_settings
from app.services.settings import profile_matches


def _live_execution(row) -> bool:
    settings = get_settings()
    return bool(
        row.trading_mode == "live"
        and row.live_trading_enabled
        and not row.emergency_stop
        and row.reconciliation_ok is True
        and (settings.coinbase_order_submission or settings.uses_mock_exchange)
    )


def build_overview(db: Session) -> dict:
    row = require_settings(db)
    paper_snaps = list(
        reversed(
            db.scalars(
                select(PortfolioSnapshot)
                .where(PortfolioSnapshot.source == "paper")
                .options(selectinload(PortfolioSnapshot.balances))
                .order_by(PortfolioSnapshot.observed_at.desc(), PortfolioSnapshot.id.desc())
                .limit(500)
            ).all()
        )
    )
    latest = paper_snaps[-1] if paper_snaps else None
    exchange = db.scalar(
        select(PortfolioSnapshot)
        .where(PortfolioSnapshot.source == "exchange")
        .options(selectinload(PortfolioSnapshot.balances))
        .order_by(PortfolioSnapshot.observed_at.desc(), PortfolioSnapshot.id.desc())
        .limit(1)
    )
    events = db.scalars(select(RiskEvent).order_by(RiskEvent.created_at.desc()).limit(5)).all()
    totals = [snap.total_value for snap in paper_snaps if snap.total_value is not None]
    drawdown = max_drawdown_ratio(totals)
    return {
        "mode": row.trading_mode,
        "live_trading_enabled": row.live_trading_enabled,
        "bot_status": row.bot_status,
        "emergency_stop": row.emergency_stop,
        "data_source": "mock" if row.data_source == "mock" else "coinbase",
        "risk_profile": row.risk_profile,
        "risk_parameters_match_profile": profile_matches(row),
        "execution": {
            "enabled": _live_execution(row),
            "reason": (
                "The worker can send Coinbase orders for the confirmed portfolio."
                if _live_execution(row)
                else "Live orders stay off. The worker can fill the paper book only."
            ),
            "reconciliation_ok": row.reconciliation_ok,
            "emergency_stop": row.emergency_stop,
        },
        "worker": {
            "scheduler_enabled": get_settings().scheduler_enabled,
            "interval_seconds": row.trading_interval_seconds,
            "status": row.bot_status,
        },
        "portfolio": {"uuid": row.portfolio_uuid, "name": row.portfolio_name},
        "paper": _paper_block(row, latest, paper_snaps, drawdown),
        "exchange_snapshot": _exchange_block(exchange),
        "equity_curve": [
            {"observed_at": _iso(snap.observed_at), "total_value": money_str(snap.total_value)}
            for snap in paper_snaps
            if snap.total_value is not None
        ],
        "last_sync_at": _iso(row.last_sync_at),
        "last_mark_at": _iso(row.last_mark_at),
        "last_cycle_at": _iso(row.last_cycle_at),
        "recent_risk_events": [
            {
                "severity": event.severity,
                "code": event.code,
                "message": event.message,
                "created_at": _iso(event.created_at),
            }
            for event in events
        ],
        "notes": [
            "Paper inventory is the experiment. An exchange snapshot is a read-only observation and does not replace the paper book.",
            "Net return compares the paper mark with starting capital. Infrastructure and AI costs are tracked separately and are not subtracted yet.",
            "The worker runs one paper cycle at a time when it is started. The emergency stop skips that cycle.",
            "A 24 hour move beyond 25 percent, a stale price, a wide or missing spread, or a venue error blocks new entries.",
        ],
    }


def _paper_block(row, latest, snaps, drawdown) -> dict:
    daily = _daily_performance(snaps)
    balances = []
    if latest is not None:
        balances = [
            {
                "asset": line.asset,
                "quantity": money_str(line.quantity),
                "price": money_str(line.price),
                "market_value": money_str(line.market_value),
                "is_cash": line.is_cash,
            }
            for line in latest.balances
        ]
    return {
        "total_value": money_str(latest.total_value) if latest else None,
        "starting_capital": money_str(row.paper_starting_capital_usd),
        "starting_sol": money_str(row.paper_starting_sol),
        "available_cash": money_str(latest.cash_value) if latest else None,
        "invested_capital": money_str(latest.invested_value) if latest else None,
        "unrealized_pnl": money_str(latest.unrealized_pnl) if latest else None,
        "realized_pnl": money_str(row.paper_realized_pnl_usd),
        "fees": money_str(row.paper_fees_usd),
        "infrastructure_cost": money_str(row.infrastructure_cost_usd),
        "ai_cost": money_str(row.ai_cost_usd),
        "net_return_pct": money_str(latest.net_return_pct) if latest else None,
        "daily_performance_pct": money_str(daily),
        "max_drawdown_pct": money_str(drawdown * Decimal("100")) if drawdown is not None else None,
        "usdc_peg_assumed": bool(latest.usdc_peg_assumed) if latest else False,
        "balances": balances,
    }


def _exchange_block(snapshot) -> dict | None:
    if snapshot is None:
        return None
    return {
        "portfolio_uuid": snapshot.portfolio_uuid,
        "portfolio_name": snapshot.portfolio_name,
        "total_value": money_str(snapshot.total_value),
        "reported_total_value": money_str(snapshot.reported_total_value),
        "cash_value": money_str(snapshot.cash_value),
        "invested_value": money_str(snapshot.invested_value),
        "books_reconciled": snapshot.books_reconciled,
        "float_fields_used": snapshot.float_fields_used,
        "usdc_peg_assumed": snapshot.usdc_peg_assumed,
        "is_mock": snapshot.is_mock,
        "observed_at": _iso(snapshot.observed_at),
        "balances": [
            {
                "asset": line.asset,
                "quantity": money_str(line.quantity),
                "available": money_str(line.available),
                "market_value": money_str(line.market_value),
                "is_cash": line.is_cash,
            }
            for line in snapshot.balances
        ],
    }


def _daily_performance(snaps) -> Decimal | None:
    valued = [snap for snap in snaps if snap.total_value is not None]
    if len(valued) < 2:
        return None
    latest = valued[-1]
    cutoff = ensure_utc(latest.observed_at) - timedelta(hours=24)
    prior = None
    for snap in valued:
        if ensure_utc(snap.observed_at) <= cutoff:
            prior = snap
    if prior is None or prior.total_value == 0:
        return None
    return (latest.total_value - prior.total_value) / prior.total_value * Decimal("100")


def _iso(value):
    if value is None:
        return None
    return ensure_utc(value).isoformat()

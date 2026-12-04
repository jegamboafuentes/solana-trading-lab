"""Portfolio selection, read-only sync, and paper marking."""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.domain.time import utcnow
from app.domain.valuation import Holding, ValuedBook, net_return_pct, value_holdings
from app.exchange.base import Exchange
from app.exchange.errors import ExchangeNotFound
from app.exchange.types import BalanceLine, KeyPermissions
from app.models import ApplicationSetting, PaperBalance, PortfolioBalance, PortfolioSnapshot
from app.services.errors import AppError
from app.services.market import latest_prices, refresh_market
from app.services.records import write_audit, write_risk

TRANSFER_WARNING = (
    "This API key includes transfer permission. Remove it. "
    "The lab will not enable live trading while a key can move funds."
)


def quantities_match(left: tuple[BalanceLine, ...], right: tuple[BalanceLine, ...]) -> bool:
    """Match account strings to a breakdown.

    Account balances are decimal strings. The portfolio breakdown documents
    spot quantities as JSON numbers, so a value can drift by a few parts in
    1e8 from the string on the account. An asset that exists on only one side,
    or a larger gap, still fails.
    """
    absolute = Decimal("0.00000001")
    relative = Decimal("0.0000001")
    a = _totals(left)
    b = _totals(right)
    if set(a) != set(b):
        return False
    for asset in a:
        left_qty, left_float = a[asset]
        right_qty, right_float = b[asset]
        delta = abs(left_qty - right_qty)
        if delta <= absolute:
            continue
        if not (left_float or right_float):
            return False
        scale = max(abs(left_qty), abs(right_qty), Decimal("1"))
        if delta / scale > relative:
            return False
    return True


def locked_portfolio_uuid(env_uuid: str, permissions: KeyPermissions) -> str | None:
    configured = env_uuid.strip() or None
    scoped = permissions.portfolio_uuid or None
    if configured and scoped and configured != scoped:
        raise AppError(
            "portfolio_mismatch",
            "COINBASE_PORTFOLIO_UUID does not match the portfolio bound to this API key.",
            409,
        )
    return configured or scoped


def list_visible_portfolios(exchange: Exchange, env_uuid: str):
    permissions = exchange.get_key_permissions()
    _require_view(permissions)
    locked = locked_portfolio_uuid(env_uuid, permissions)
    portfolios = [item for item in exchange.list_portfolios() if not item.deleted]
    if locked:
        portfolios = [item for item in portfolios if item.uuid == locked]
    return portfolios, permissions, locked


def select_portfolio(db: Session, exchange: Exchange, settings: Settings, portfolio_uuid: str) -> None:
    row = require_settings(db)
    portfolios, _permissions, locked = list_visible_portfolios(exchange, settings.coinbase_portfolio_uuid)
    if locked and portfolio_uuid != locked:
        raise AppError("portfolio_not_allowed", "This process can read only the configured portfolio.", 403)
    match = next((item for item in portfolios if item.uuid == portfolio_uuid), None)
    if match is None:
        raise AppError("portfolio_not_found", "That portfolio is not available to this API key.", 404)
    row.portfolio_uuid = match.uuid
    row.portfolio_name = match.name
    row.updated_at = utcnow()
    write_audit(db, "portfolio_selected", {"portfolio_uuid": match.uuid, "portfolio_name": match.name})
    db.commit()


def sync_portfolio(db: Session, exchange: Exchange, settings: Settings) -> dict:
    row = require_settings(db)
    permissions = exchange.get_key_permissions()
    _require_view(permissions)
    warnings: list[str] = []
    if permissions.can_transfer:
        write_risk(db, "critical", "transfer_permission", TRANSFER_WARNING, {})
        warnings.append(TRANSFER_WARNING)
    locked = locked_portfolio_uuid(settings.coinbase_portfolio_uuid, permissions)
    portfolio_uuid = locked or row.portfolio_uuid
    if not portfolio_uuid:
        raise AppError(
            "portfolio_not_selected",
            "Select the trading portfolio before syncing. The lab does not guess one.",
            409,
        )
    if locked and row.portfolio_uuid not in {None, locked}:
        raise AppError("portfolio_not_allowed", "This process can read only the configured portfolio.", 403)
    try:
        breakdown = exchange.get_portfolio_breakdown(portfolio_uuid)
        accounts = exchange.list_accounts(portfolio_uuid)
    except ExchangeNotFound as exc:
        raise AppError("portfolio_not_found", "The selected portfolio was not found.", 404) from exc
    matched = quantities_match(breakdown.balances, accounts)
    row.reconciliation_ok = matched
    if not matched:
        write_risk(
            db,
            "critical",
            "portfolio_unreconciled",
            "Portfolio breakdown quantities do not match account balances. New entries stay disabled.",
            {"portfolio_uuid": portfolio_uuid},
        )
        warnings.append("Portfolio quantities did not reconcile. New entries stay disabled.")
    row.portfolio_uuid = breakdown.portfolio.uuid
    row.portfolio_name = breakdown.portfolio.name
    refresh_market(db, exchange, list(row.token_whitelist))
    prices = latest_prices(db)
    _assign_missing_entries(db, prices)
    book = value_holdings(_holdings_from_lines(breakdown.balances), prices)
    now = utcnow()
    snapshot = _persist_snapshot(
        db,
        source="exchange",
        book=book,
        portfolio_uuid=breakdown.portfolio.uuid,
        portfolio_name=breakdown.portfolio.name,
        reported_total=breakdown.reported_total_value,
        books_reconciled=matched,
        float_fields_used=breakdown.used_float_fields,
        is_mock=exchange.is_mock,
        realized=row.paper_realized_pnl_usd,
        fees=row.paper_fees_usd,
        starting=row.paper_starting_capital_usd,
        observed_at=now,
    )
    _mark_paper(db, row, prices, exchange.is_mock, now)
    row.last_sync_at = now
    row.data_source = exchange.name
    row.updated_at = now
    write_audit(
        db,
        "portfolio_synced",
        {
            "portfolio_uuid": portfolio_uuid,
            "books_reconciled": matched,
            "data_source": exchange.name,
            "float_fields_used": breakdown.used_float_fields,
        },
    )
    db.commit()
    return {
        "warnings": warnings,
        "books_reconciled": matched,
        "float_fields_used": breakdown.used_float_fields,
        "portfolio_uuid": snapshot.portfolio_uuid,
        "portfolio_name": snapshot.portfolio_name,
        "total_value": snapshot.total_value,
    }


def mark_paper_from_prices(db: Session, prices: dict[str, Decimal], is_mock: bool) -> None:
    row = require_settings(db)
    _assign_missing_entries(db, prices)
    _mark_paper(db, row, prices, is_mock, utcnow())
    db.commit()


def refresh_and_mark(db: Session, exchange: Exchange) -> None:
    row = require_settings(db)
    refresh_market(db, exchange, list(row.token_whitelist))
    prices = latest_prices(db)
    _assign_missing_entries(db, prices)
    now = utcnow()
    _mark_paper(db, row, prices, exchange.is_mock, now)
    row.data_source = exchange.name
    row.updated_at = now
    write_audit(db, "market_refreshed", {"data_source": exchange.name, "symbols": list(row.token_whitelist)})
    db.commit()


def require_settings(db: Session) -> ApplicationSetting:
    row = db.get(ApplicationSetting, 1)
    if row is None:
        raise AppError("not_ready", "Application settings are not initialized.", 500)
    return row


def _require_view(permissions: KeyPermissions) -> None:
    if not permissions.can_view:
        raise AppError("missing_view_permission", "The API key needs view permission.", 403)


def _totals(lines: tuple[BalanceLine, ...]) -> dict[str, tuple[Decimal, bool]]:
    totals: dict[str, Decimal] = {}
    floated: dict[str, bool] = {}
    for line in lines:
        if line.total == 0:
            continue
        totals[line.asset] = totals.get(line.asset, Decimal("0")) + line.total
        floated[line.asset] = floated.get(line.asset, False) or line.quantity_from_float
    return {asset: (totals[asset], floated[asset]) for asset in totals}


def _holdings_from_lines(lines: tuple[BalanceLine, ...]) -> list[Holding]:
    return [
        Holding(
            asset=line.asset,
            quantity=line.total,
            is_cash=line.is_cash,
            average_entry_price=line.average_entry_price,
            available=line.available,
            hold=line.hold,
        )
        for line in lines
    ]


def _assign_missing_entries(db: Session, prices: dict[str, Decimal]) -> None:
    balances = db.scalars(select(PaperBalance)).all()
    now = utcnow()
    for balance in balances:
        if balance.asset in {"USD", "USDC"}:
            continue
        price = prices.get(balance.asset)
        if price is not None and balance.average_entry_price is None:
            balance.average_entry_price = price
            balance.updated_at = now


def mark_paper(db: Session, row: ApplicationSetting, prices: dict[str, Decimal], is_mock: bool, now) -> None:
    _mark_paper(db, row, prices, is_mock, now)


def _mark_paper(db: Session, row: ApplicationSetting, prices: dict[str, Decimal], is_mock: bool, now) -> None:
    balances = db.scalars(select(PaperBalance)).all()
    holdings = [
        Holding(
            asset=balance.asset,
            quantity=balance.quantity,
            is_cash=balance.asset in {"USD", "USDC"},
            average_entry_price=balance.average_entry_price,
            available=balance.quantity,
            hold=Decimal("0"),
        )
        for balance in balances
    ]
    book = value_holdings(holdings, prices)
    if row.paper_starting_capital_usd is None and book.total is not None:
        row.paper_starting_capital_usd = book.total
    _persist_snapshot(
        db,
        source="paper",
        book=book,
        portfolio_uuid=None,
        portfolio_name="Paper",
        reported_total=None,
        books_reconciled=None,
        float_fields_used=False,
        is_mock=is_mock,
        realized=row.paper_realized_pnl_usd,
        fees=row.paper_fees_usd,
        starting=row.paper_starting_capital_usd,
        observed_at=now,
    )
    row.last_mark_at = now


def _persist_snapshot(
    db: Session,
    *,
    source: str,
    book: ValuedBook,
    portfolio_uuid: str | None,
    portfolio_name: str | None,
    reported_total: Decimal | None,
    books_reconciled: bool | None,
    float_fields_used: bool,
    is_mock: bool,
    realized: Decimal,
    fees: Decimal,
    starting: Decimal | None,
    observed_at,
) -> PortfolioSnapshot:
    net = None
    if book.total is not None and starting is not None:
        net = net_return_pct(book.total, starting)
    snapshot = PortfolioSnapshot(
        source=source,
        portfolio_uuid=portfolio_uuid,
        portfolio_name=portfolio_name,
        quote_currency="USD",
        total_value=book.total,
        cash_value=book.cash,
        invested_value=book.invested,
        unrealized_pnl=book.unrealized,
        realized_pnl=realized,
        fees_total=fees,
        net_return_pct=net,
        reported_total_value=reported_total,
        books_reconciled=books_reconciled,
        float_fields_used=float_fields_used,
        usdc_peg_assumed=book.usdc_peg_assumed,
        is_mock=is_mock,
        observed_at=observed_at,
    )
    for line in book.lines:
        snapshot.balances.append(
            PortfolioBalance(
                asset=line.asset,
                quantity=line.quantity,
                available=line.available,
                hold=line.hold,
                price=line.price,
                market_value=line.market_value,
                is_cash=line.is_cash,
                average_entry_price=line.average_entry_price,
            )
        )
    db.add(snapshot)
    return snapshot

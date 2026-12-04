"""One worker thread. A cycle that is still running is skipped, not overlapped."""

import logging
import threading

from sqlalchemy.orm import Session

from app.config import get_settings
from app.domain.constants import DEFAULT_INTERVAL_SECONDS
from app.domain.time import utcnow
from app.exchange.base import Exchange
from app.exchange.errors import ExchangeError
from app.exchange.factory import build_exchange
from app.models import BotExecutionLog
from app.services.cycle import run_paper_cycle
from app.services.execution import live_block_reason, run_live_cycle
from app.services.portfolio import require_settings
from app.services.records import write_audit, write_risk

logger = logging.getLogger(__name__)


class CycleRunner:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def loop(self) -> None:
        while not self._stop.is_set():
            interval = DEFAULT_INTERVAL_SECONDS
            try:
                settings = get_settings()
                exchange = build_exchange(settings)
                from app.database import session_scope

                with session_scope() as db:
                    interval = max(60, int(require_settings(db).trading_interval_seconds))
                    self.run_once(db, exchange)
            except Exception:
                logger.exception("The worker cycle failed")
            if self._stop.wait(interval):
                return

    def run_once(self, db: Session, exchange: Exchange) -> dict:
        if not self._lock.acquire(blocking=False):
            write_audit(db, "cycle_skipped", {"reason": "overlap"})
            db.commit()
            return {"skipped": "overlap", "placed": False}
        try:
            try:
                result = _execute(db, exchange)
            except ExchangeError:
                db.rollback()
                now = utcnow()
                row = require_settings(db)
                row.bot_status = "halted"
                row.last_cycle_at = now
                row.updated_at = now
                write_risk(
                    db,
                    "critical",
                    "exchange_unavailable",
                    "The venue request failed. This cycle placed nothing.",
                    {},
                )
                write_audit(db, "cycle_halted", {"reason": "exchange_unavailable"})
                _log(db, "halted", row.trading_mode, {"reason": "exchange_unavailable"}, now)
                db.commit()
                return {"halted": "exchange_unavailable", "placed": False, "mode": row.trading_mode}
            db.commit()
            return result
        finally:
            self._lock.release()


def start_scheduler() -> CycleRunner:
    runner = CycleRunner()
    thread = threading.Thread(target=runner.loop, name="lab-cycle", daemon=True)
    thread.start()
    return runner


def _execute(db: Session, exchange: Exchange) -> dict:
    row = require_settings(db)
    started = utcnow()
    settings = get_settings()
    if row.trading_mode == "live" or row.live_trading_enabled:
        reason = live_block_reason(row, exchange, settings)
        if reason:
            row.bot_status = "halted"
            row.last_cycle_at = started
            row.updated_at = started
            write_audit(db, "live_cycle_blocked", {"reason": reason})
            _log(db, "halted", "live", {"reason": reason}, started)
            return {"mode": "live", "halted": reason, "placed": False, "signals": [], "fills": []}
        result = run_live_cycle(db, exchange, settings)
        _log(db, "completed" if result["halted"] is None else "halted", "live", {"halted": result["halted"]}, started)
        result["interval_seconds"] = row.trading_interval_seconds
        return result
    result = run_paper_cycle(db, exchange)
    row = require_settings(db)
    row.bot_status = "halted" if result["halted"] else "running"
    _log(db, "halted" if result["halted"] else "completed", "paper", {"halted": result["halted"], "fills": len(result["fills"])}, started)
    result["placed"] = False
    result["interval_seconds"] = row.trading_interval_seconds
    return result


def _log(db: Session, status: str, mode: str, summary: dict, started) -> None:
    db.add(
        BotExecutionLog(
            started_at=started,
            finished_at=utcnow(),
            status=status,
            mode=mode,
            summary=summary,
        )
    )

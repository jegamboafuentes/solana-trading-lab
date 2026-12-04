"""Audit log and risk events. Details must already be free of secrets."""

from app.domain.time import utcnow
from app.models import AuditLog, RiskEvent
from sqlalchemy.orm import Session


def write_audit(db: Session, action: str, details: dict | None = None, actor: str = "admin") -> None:
    db.add(
        AuditLog(
            actor=actor,
            action=action,
            details=details or {},
            created_at=utcnow(),
        )
    )


def write_risk(db: Session, severity: str, code: str, message: str, details: dict | None = None) -> None:
    db.add(
        RiskEvent(
            severity=severity,
            code=code,
            message=message,
            details=details or {},
            created_at=utcnow(),
        )
    )

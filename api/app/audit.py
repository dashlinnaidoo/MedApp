from sqlalchemy.orm import Session

from .models import AuditLog


def record(
    db: Session,
    *,
    practice_id: str,
    actor: str,
    action: str,
    entity: str,
    entity_id: str,
    detail: dict | None = None,
) -> None:
    db.add(
        AuditLog(
            practice_id=practice_id,
            actor=actor,
            action=action,
            entity=entity,
            entity_id=entity_id,
            detail=detail or {},
        )
    )

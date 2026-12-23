"""Links that open one document, once, within five minutes.

The phone app can't print, so it opens the document on the practice website. The
link carries a random secret instead of the patient's sign-in. Only its hash is kept.
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from .models import DocumentLink, Patient

LASTS = timedelta(minutes=5)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def make(db: Session, patient: Patient, kind: str, document_id: str) -> tuple[str, datetime]:
    """The secret and when it runs out. The caller has checked that they may see it, and commits."""
    now = datetime.now(timezone.utc)
    # Old ones are no use to anyone.
    db.execute(
        delete(DocumentLink)
        .where(DocumentLink.patient_id == patient.id, DocumentLink.expires_at < now)
        .execution_options(synchronize_session=False)
    )
    token = secrets.token_urlsafe(32)
    db.add(
        DocumentLink(
            practice_id=patient.practice_id,
            patient_id=patient.id,
            kind=kind,
            document_id=document_id,
            token_hash=_hash(token),
            expires_at=now + LASTS,
        )
    )
    return token, now + LASTS


def use(db: Session, token: str) -> DocumentLink | None:
    """Spend the link. Of two people opening it at once, one gets it. The caller commits."""
    now = datetime.now(timezone.utc)
    spent = db.scalar(
        update(DocumentLink)
        .where(
            DocumentLink.token_hash == _hash(token),
            DocumentLink.used_at.is_(None),
            DocumentLink.expires_at > now,
        )
        .values(used_at=now)
        .returning(DocumentLink.id)
        .execution_options(synchronize_session=False)
    )
    return db.get(DocumentLink, spent) if spent else None

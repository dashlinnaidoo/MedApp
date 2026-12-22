"""Things to do once a change is safely saved: push messages and live screens.

``after_commit(db, fn)`` runs ``fn`` after the session's transaction commits.
If the change is rolled back, ``fn`` never runs. By then the locks are gone, so
a slow push server holds nobody up. ``fn`` can't use the same session: open a
new one with ``fresh_session(db)`` made beforehand.
"""

import logging
from collections.abc import Callable

from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker

log = logging.getLogger(__name__)
_KEY = "after_commit"


def after_commit(db: Session, fn: Callable[[], None], *, once: str | None = None) -> None:
    """``once`` names work that only needs doing one time per save."""
    db.info.setdefault(_KEY, {})[once or object()] = fn


def fresh_session(db: Session) -> sessionmaker:
    return sessionmaker(bind=db.get_bind(), autoflush=False, expire_on_commit=False)


@event.listens_for(Session, "after_commit")
def _run(db: Session) -> None:
    if db.in_nested_transaction():
        return  # only a savepoint; the real save comes later
    for fn in db.info.pop(_KEY, {}).values():
        try:
            fn()
        except Exception:
            # The change itself is saved, so a failed message mustn't look like a failed save.
            log.exception("After-save work failed")


@event.listens_for(Session, "after_rollback")
def _forget(db: Session) -> None:
    db.info.pop(_KEY, None)

"""safer sign-in: counted tries, and two-step sign-in that starts after a first right code

Revision ID: 0013
Revises: 0010
Create Date: 2026-12-23 00:10:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
# 0011 and 0012 are written on other branches. Point this at "0012" when they are merged.
down_revision: Union[str, Sequence[str], None] = "0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "attempts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_attempts_key"), "attempts", ["key"], unique=False)
    op.add_column("staff_users", sa.Column("mfa_pending_secret", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("staff_users", "mfa_pending_secret")
    op.drop_index(op.f("ix_attempts_key"), table_name="attempts")
    op.drop_table("attempts")

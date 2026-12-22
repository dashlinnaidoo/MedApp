"""getting ready for a visit: wrong tries on the link, and the form as it was answered

Revision ID: 0011
Revises: 0009
Create Date: 2026-12-22 23:55:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
# 0010 is written on another branch. Point this at "0010" when both are merged.
down_revision: Union[str, Sequence[str], None] = "0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("visit_preps", sa.Column("attempts", sa.Integer(), nullable=True))
    op.add_column("form_responses", sa.Column("form_snapshot", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("form_responses", "form_snapshot")
    op.drop_column("visit_preps", "attempts")

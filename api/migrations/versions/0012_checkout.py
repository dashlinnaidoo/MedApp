"""checkout: one-time document links, times that open at night, who gets follow-up messages

Revision ID: 0012
Revises: 0010
Create Date: 2026-12-23 08:00:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
# 0011 is written on another branch. Point this at "0011" when both are merged.
down_revision: Union[str, Sequence[str], None] = "0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SWITCHES = ("send_follow_up_invites", "send_missed_visit_messages", "send_account_reminders")


def upgrade() -> None:
    op.create_table(
        "document_links",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("practice_id", sa.String(36), sa.ForeignKey("practices.id"), nullable=False),
        sa.Column("patient_id", sa.String(36), sa.ForeignKey("patients.id"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("document_id", sa.String(36), nullable=False),
        sa.Column("token_hash", sa.String(100), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_document_links_practice_id", "document_links", ["practice_id"])
    op.create_index("ix_document_links_token_hash", "document_links", ["token_hash"], unique=True)
    op.create_table(
        "opened_times",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("practice_id", sa.String(36), sa.ForeignKey("practices.id"), nullable=False),
        sa.Column("practitioner_id", sa.String(36), sa.ForeignKey("staff_users.id"), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=False),
        sa.Column("not_to", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("practitioner_id", "starts_at"),
    )
    op.create_index("ix_opened_times_practice_id", "opened_times", ["practice_id"])
    for name in SWITCHES:
        op.add_column("practices", sa.Column(name, sa.Boolean(), nullable=True))
    with op.batch_alter_table("repeat_requests") as t:
        t.add_column(sa.Column("new_consultation_id", sa.String(36), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("repeat_requests") as t:
        t.drop_column("new_consultation_id")
    for name in reversed(SWITCHES):
        op.drop_column("practices", name)
    op.drop_table("opened_times")
    op.drop_table("document_links")

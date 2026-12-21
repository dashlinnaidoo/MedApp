"""doctors control their calendar: days off, practice closures and whether
they work on public holidays

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-21 23:30:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0008'
down_revision: Union[str, Sequence[str], None] = '0007'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'days_off',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('practitioner_id', sa.String(length=36), nullable=True),
        sa.Column('first_day', sa.Date(), nullable=False),
        sa.Column('last_day', sa.Date(), nullable=False),
        sa.Column('reason', sa.String(length=100), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id']),
        sa.ForeignKeyConstraint(['practitioner_id'], ['staff_users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_days_off_practice_id', 'days_off', ['practice_id'])
    op.create_index('ix_days_off_practitioner_id', 'days_off', ['practitioner_id'])
    op.add_column('staff_users', sa.Column('works_public_holidays', sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column('staff_users', 'works_public_holidays')
    op.drop_index('ix_days_off_practitioner_id', table_name='days_off')
    op.drop_index('ix_days_off_practice_id', table_name='days_off')
    op.drop_table('days_off')

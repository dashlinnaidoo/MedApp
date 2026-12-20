"""practice contact and VAT details; staff HPCSA number and qualification;
sick note fitness and diagnosis consent

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-20 21:30:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0005'
down_revision: Union[str, Sequence[str], None] = '0004'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('practices', sa.Column('address', sa.Text(), nullable=True))
    op.add_column('practices', sa.Column('phone', sa.String(length=30), nullable=True))
    op.add_column('practices', sa.Column('email', sa.String(length=254), nullable=True))
    op.add_column('practices', sa.Column('vat_number', sa.String(length=20), nullable=True))
    op.add_column('staff_users', sa.Column('hpcsa_number', sa.String(length=20), nullable=True))
    op.add_column('staff_users', sa.Column('qualification', sa.String(length=100), nullable=True))
    op.add_column('consultations', sa.Column('sick_note_fitness', sa.String(length=20), nullable=True))
    op.add_column('consultations', sa.Column('sick_note_show_diagnosis', sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column('consultations', 'sick_note_show_diagnosis')
    op.drop_column('consultations', 'sick_note_fitness')
    op.drop_column('staff_users', 'qualification')
    op.drop_column('staff_users', 'hpcsa_number')
    op.drop_column('practices', 'vat_number')
    op.drop_column('practices', 'email')
    op.drop_column('practices', 'phone')
    op.drop_column('practices', 'address')

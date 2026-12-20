"""patients sign up on the phone: sign-up codes, main member details;
doctor's procedures typed as text for billing

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-20 23:50:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0007'
down_revision: Union[str, Sequence[str], None] = '0006'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'signup_codes',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('mobile_number', sa.String(length=20), nullable=False),
        sa.Column('code_hash', sa.String(length=100), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('patient_id', sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id']),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_signup_codes_practice_id', 'signup_codes', ['practice_id'])
    op.create_index('ix_signup_codes_mobile_number', 'signup_codes', ['mobile_number'])
    op.add_column('patients', sa.Column('main_member_name', sa.String(length=200), nullable=True))
    op.add_column('patients', sa.Column('main_member_id_number', sa.String(length=30), nullable=True))
    op.add_column('consultations', sa.Column('procedures_note', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('consultations', 'procedures_note')
    op.drop_column('patients', 'main_member_id_number')
    op.drop_column('patients', 'main_member_name')
    op.drop_index('ix_signup_codes_mobile_number', table_name='signup_codes')
    op.drop_index('ix_signup_codes_practice_id', table_name='signup_codes')
    op.drop_table('signup_codes')

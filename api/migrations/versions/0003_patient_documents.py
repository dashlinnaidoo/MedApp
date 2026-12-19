"""scanned patient documents (medical aid cards, prescriptions, sick notes)

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-19 20:30:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0003'
down_revision: Union[str, Sequence[str], None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'patient_documents',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('patient_id', sa.String(length=36), nullable=False),
        sa.Column('kind', sa.Enum('medical_aid_card', 'prescription', 'sick_note', name='documentkind'),
                  nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('note', sa.Text(), nullable=False),
        sa.Column('issued_on', sa.Date(), nullable=True),
        sa.Column('covers_from', sa.Date(), nullable=True),
        sa.Column('covers_to', sa.Date(), nullable=True),
        sa.Column('content_type', sa.String(length=50), nullable=False),
        sa.Column('size_bytes', sa.Integer(), nullable=False),
        sa.Column('content', sa.LargeBinary(), nullable=False),
        sa.Column('uploaded_by', sa.String(length=100), nullable=False),
        sa.Column('uploaded_by_name', sa.String(length=200), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('removed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('removed_by', sa.String(length=100), nullable=True),
        sa.Column('removed_reason', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id']),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_patient_documents_patient_id'), 'patient_documents', ['patient_id'])
    op.create_index(op.f('ix_patient_documents_practice_id'), 'patient_documents', ['practice_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_patient_documents_practice_id'), table_name='patient_documents')
    op.drop_index(op.f('ix_patient_documents_patient_id'), table_name='patient_documents')
    op.drop_table('patient_documents')
    sa.Enum(name='documentkind').drop(op.get_bind(), checkfirst=True)

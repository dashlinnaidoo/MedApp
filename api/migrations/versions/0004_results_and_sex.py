"""blood and radiology results; patient sex; sick note start date; claim note

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-19 21:30:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0004'
down_revision: Union[str, Sequence[str], None] = '0003'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('patients', sa.Column('sex', sa.String(length=10), nullable=True))
    op.add_column('consultations', sa.Column('sick_note_from', sa.Date(), nullable=True))
    op.add_column('invoices', sa.Column('claim_note', sa.String(length=300), nullable=True))
    if op.get_bind().dialect.name == 'postgresql':
        with op.get_context().autocommit_block():
            op.execute("ALTER TYPE documentkind ADD VALUE IF NOT EXISTS 'lab_report'")
            op.execute("ALTER TYPE documentkind ADD VALUE IF NOT EXISTS 'radiology_report'")
    op.create_table(
        'patient_results',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('patient_id', sa.String(length=36), nullable=False),
        sa.Column('kind', sa.Enum('lab', 'radiology', name='resultkind'), nullable=False),
        sa.Column('taken_on', sa.Date(), nullable=False),
        sa.Column('provider', sa.String(length=100), nullable=False),
        sa.Column('reference', sa.String(length=50), nullable=False),
        sa.Column('panel', sa.String(length=100), nullable=False),
        sa.Column('values', sa.JSON(), nullable=False),
        sa.Column('modality', sa.String(length=50), nullable=False),
        sa.Column('body_region', sa.String(length=50), nullable=False),
        sa.Column('laterality', sa.String(length=20), nullable=False),
        sa.Column('radiologist', sa.String(length=200), nullable=False),
        sa.Column('report', sa.Text(), nullable=False),
        sa.Column('impression', sa.Text(), nullable=False),
        sa.Column('finding', sa.String(length=20), nullable=False),
        sa.Column('comment', sa.Text(), nullable=False),
        sa.Column('document_id', sa.String(length=36), nullable=True),
        sa.Column('entered_by', sa.String(length=36), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('reviewed_by', sa.String(length=36), nullable=True),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('released_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('patient_flag', sa.String(length=20), nullable=True),
        sa.Column('patient_note', sa.Text(), nullable=False),
        sa.Column('removed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('removed_reason', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['document_id'], ['patient_documents.id']),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id']),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_patient_results_patient_id'), 'patient_results', ['patient_id'])
    op.create_index(op.f('ix_patient_results_practice_id'), 'patient_results', ['practice_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_patient_results_practice_id'), table_name='patient_results')
    op.drop_index(op.f('ix_patient_results_patient_id'), table_name='patient_results')
    op.drop_table('patient_results')
    sa.Enum(name='resultkind').drop(op.get_bind(), checkfirst=True)
    # PostgreSQL can't drop values from an enum type; the extra document kinds stay.
    op.drop_column('invoices', 'claim_note')
    op.drop_column('consultations', 'sick_note_from')
    op.drop_column('patients', 'sex')

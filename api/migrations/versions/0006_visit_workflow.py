"""practice visit workflow: medical aid verification, week-before reminders,
calling patients from the waiting room, doctor's notes, billing instructions,
patient visit summaries and scans attached to a consultation

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-20 23:30:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0006'
down_revision: Union[str, Sequence[str], None] = '0005'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if op.get_bind().dialect.name == 'postgresql':
        op.execute("ALTER TYPE appointmentstatus ADD VALUE IF NOT EXISTS 'ready_for_doctor' "
                   "AFTER 'with_nurse'")
    op.add_column('patients', sa.Column('medical_aid_verified_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('patients', sa.Column('medical_aid_verified_by', sa.String(length=200), nullable=True))
    op.add_column('appointments', sa.Column('reminder_week_sent_at', sa.DateTime(timezone=True),
                                            nullable=True))
    op.add_column('appointments', sa.Column('called_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('appointments', sa.Column('called_to', sa.String(length=20), nullable=True))
    op.add_column('appointments', sa.Column('called_by_name', sa.String(length=200), nullable=True))
    op.add_column('appointments', sa.Column('called_room', sa.String(length=50), nullable=True))
    op.add_column('consultations', sa.Column('notes', sa.Text(), nullable=True))
    op.add_column('consultations', sa.Column('patient_summary', sa.Text(), nullable=True))
    op.add_column('consultations', sa.Column('bill_to', sa.String(length=20), nullable=True))
    op.add_column('consultations', sa.Column('billing_note', sa.Text(), nullable=True))
    with op.batch_alter_table('patient_documents') as batch:
        batch.add_column(sa.Column('consultation_id', sa.String(length=36), nullable=True))
        batch.create_foreign_key('fk_patient_documents_consultation_id', 'consultations',
                                 ['consultation_id'], ['id'])
        batch.create_index('ix_patient_documents_consultation_id', ['consultation_id'])


def downgrade() -> None:
    with op.batch_alter_table('patient_documents') as batch:
        batch.drop_index('ix_patient_documents_consultation_id')
        batch.drop_constraint('fk_patient_documents_consultation_id', type_='foreignkey')
        batch.drop_column('consultation_id')
    for col in ('billing_note', 'bill_to', 'patient_summary', 'notes'):
        op.drop_column('consultations', col)
    for col in ('called_room', 'called_by_name', 'called_to', 'called_at', 'reminder_week_sent_at'):
        op.drop_column('appointments', col)
    op.drop_column('patients', 'medical_aid_verified_by')
    op.drop_column('patients', 'medical_aid_verified_at')
    # PostgreSQL can't remove a value from an enum type; 'ready_for_doctor' stays.

"""first release: tasks, timed jobs, conversations, claims, visit preparation,
waitlist, referrals, repeat requests and expected results

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-22 22:46:37

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0009'
down_revision: Union[str, Sequence[str], None] = '0008'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('job_runs',
        sa.Column('name', sa.String(length=50), nullable=False),
        sa.Column('last_started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_finished_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('name')
    )
    op.create_table('practice_forms',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('intro', sa.Text(), nullable=False),
        sa.Column('questions', sa.JSON(), nullable=False),
        sa.Column('applies_to', sa.String(length=20), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_practice_forms_practice_id', 'practice_forms', ['practice_id'])
    op.create_table('scheme_rules',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('scheme', sa.String(length=100), nullable=False),
        sa.Column('required_documents', sa.JSON(), nullable=False),
        sa.Column('how_to_claim', sa.Text(), nullable=False),
        sa.Column('authorisation_note', sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('practice_id', 'scheme')
    )
    op.create_index('ix_scheme_rules_practice_id', 'scheme_rules', ['practice_id'])
    op.create_table('visit_types',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('minutes', sa.Integer(), nullable=False),
        sa.Column('online', sa.Boolean(), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('tariff_code', sa.String(length=20), nullable=True),
        sa.Column('order', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('practice_id', 'name')
    )
    op.create_index('ix_visit_types_practice_id', 'visit_types', ['practice_id'])
    op.create_table('conversations',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('patient_id', sa.String(length=36), nullable=False),
        sa.Column('topic', sa.String(length=40), nullable=False),
        sa.Column('subject', sa.String(length=200), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('needs_staff', sa.Boolean(), nullable=False),
        sa.Column('assigned_to_id', sa.String(length=36), nullable=True),
        sa.Column('last_message_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('staff_read_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('patient_read_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['assigned_to_id'], ['staff_users.id'], ),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_conversations_patient_id', 'conversations', ['patient_id'])
    op.create_index('ix_conversations_practice_id', 'conversations', ['practice_id'])
    op.create_table('staff_devices',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('staff_id', sa.String(length=36), nullable=False),
        sa.Column('push_token', sa.String(length=200), nullable=False),
        sa.Column('platform', sa.String(length=20), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.ForeignKeyConstraint(['staff_id'], ['staff_users.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('push_token')
    )
    op.create_index('ix_staff_devices_practice_id', 'staff_devices', ['practice_id'])
    op.create_index('ix_staff_devices_staff_id', 'staff_devices', ['staff_id'])
    op.create_table('urgent_slots',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('practitioner_id', sa.String(length=36), nullable=False),
        sa.Column('weekday', sa.Integer(), nullable=False),
        sa.Column('start_time', sa.Time(), nullable=False),
        sa.Column('minutes', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.ForeignKeyConstraint(['practitioner_id'], ['staff_users.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_urgent_slots_practice_id', 'urgent_slots', ['practice_id'])
    op.create_index('ix_urgent_slots_practitioner_id', 'urgent_slots', ['practitioner_id'])
    op.create_table('waitlist_entries',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('patient_id', sa.String(length=36), nullable=False),
        sa.Column('practitioner_id', sa.String(length=36), nullable=True),
        sa.Column('from_day', sa.Date(), nullable=False),
        sa.Column('to_day', sa.Date(), nullable=False),
        sa.Column('part_of_day', sa.String(length=20), nullable=False),
        sa.Column('visit_type', sa.String(length=100), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.ForeignKeyConstraint(['practitioner_id'], ['staff_users.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_waitlist_entries_patient_id', 'waitlist_entries', ['patient_id'])
    op.create_index('ix_waitlist_entries_practice_id', 'waitlist_entries', ['practice_id'])
    op.create_table('benefit_checks',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('patient_id', sa.String(length=36), nullable=False),
        sa.Column('appointment_id', sa.String(length=36), nullable=True),
        sa.Column('membership_status', sa.String(length=20), nullable=False),
        sa.Column('valid_until', sa.Date(), nullable=True),
        sa.Column('benefits', sa.Text(), nullable=False),
        sa.Column('covers_cents', sa.Integer(), nullable=True),
        sa.Column('copay_cents', sa.Integer(), nullable=True),
        sa.Column('authorisation_required', sa.Boolean(), nullable=False),
        sa.Column('authorisation_number', sa.String(length=60), nullable=True),
        sa.Column('checked_via', sa.String(length=40), nullable=False),
        sa.Column('reference', sa.String(length=100), nullable=True),
        sa.Column('checked_by_name', sa.String(length=200), nullable=False),
        sa.Column('checked_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['appointment_id'], ['appointments.id'], ),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_benefit_checks_patient_id', 'benefit_checks', ['patient_id'])
    op.create_index('ix_benefit_checks_practice_id', 'benefit_checks', ['practice_id'])
    op.create_table('conversation_messages',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('conversation_id', sa.String(length=36), nullable=False),
        sa.Column('sender', sa.String(length=20), nullable=False),
        sa.Column('sender_name', sa.String(length=200), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('action', sa.String(length=40), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_conversation_messages_conversation_id', 'conversation_messages', ['conversation_id'])
    op.create_index('ix_conversation_messages_practice_id', 'conversation_messages', ['practice_id'])
    op.create_table('form_responses',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('form_id', sa.String(length=36), nullable=False),
        sa.Column('form_version', sa.Integer(), nullable=False),
        sa.Column('patient_id', sa.String(length=36), nullable=False),
        sa.Column('appointment_id', sa.String(length=36), nullable=True),
        sa.Column('answers', sa.JSON(), nullable=False),
        sa.Column('signed_name', sa.String(length=200), nullable=False),
        sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['appointment_id'], ['appointments.id'], ),
        sa.ForeignKeyConstraint(['form_id'], ['practice_forms.id'], ),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_form_responses_form_id', 'form_responses', ['form_id'])
    op.create_index('ix_form_responses_patient_id', 'form_responses', ['patient_id'])
    op.create_index('ix_form_responses_practice_id', 'form_responses', ['practice_id'])
    op.create_table('visit_preps',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('appointment_id', sa.String(length=36), nullable=False),
        sa.Column('token_hash', sa.String(length=100), nullable=True),
        sa.Column('link_sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('details_confirmed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('forms_completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('consent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('cost_shown', sa.JSON(), nullable=True),
        sa.Column('cost_accepted_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['appointment_id'], ['appointments.id'], ),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('appointment_id')
    )
    op.create_index('ix_visit_preps_practice_id', 'visit_preps', ['practice_id'])
    op.create_index('ix_visit_preps_token_hash', 'visit_preps', ['token_hash'])
    op.create_table('waitlist_offers',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('entry_id', sa.String(length=36), nullable=False),
        sa.Column('practitioner_id', sa.String(length=36), nullable=False),
        sa.Column('starts_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('duration_minutes', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['entry_id'], ['waitlist_entries.id'], ),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.ForeignKeyConstraint(['practitioner_id'], ['staff_users.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_waitlist_offers_entry_id', 'waitlist_offers', ['entry_id'])
    op.create_index('ix_waitlist_offers_practice_id', 'waitlist_offers', ['practice_id'])
    op.create_table('referrals',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('patient_id', sa.String(length=36), nullable=False),
        sa.Column('consultation_id', sa.String(length=36), nullable=True),
        sa.Column('practitioner_id', sa.String(length=36), nullable=False),
        sa.Column('to_name', sa.String(length=200), nullable=False),
        sa.Column('to_speciality', sa.String(length=100), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('letter', sa.Text(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('issued_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('follow_up_on', sa.Date(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['consultation_id'], ['consultations.id'], ),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.ForeignKeyConstraint(['practitioner_id'], ['staff_users.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_referrals_patient_id', 'referrals', ['patient_id'])
    op.create_index('ix_referrals_practice_id', 'referrals', ['practice_id'])
    op.create_table('repeat_requests',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('patient_id', sa.String(length=36), nullable=False),
        sa.Column('requested_by_id', sa.String(length=36), nullable=False),
        sa.Column('consultation_id', sa.String(length=36), nullable=False),
        sa.Column('prescription', sa.JSON(), nullable=False),
        sa.Column('note', sa.Text(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('decided_by', sa.String(length=36), nullable=True),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('decision_note', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['consultation_id'], ['consultations.id'], ),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.ForeignKeyConstraint(['requested_by_id'], ['patients.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_repeat_requests_patient_id', 'repeat_requests', ['patient_id'])
    op.create_index('ix_repeat_requests_practice_id', 'repeat_requests', ['practice_id'])
    op.create_table('claims',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('invoice_id', sa.String(length=36), nullable=False),
        sa.Column('patient_id', sa.String(length=36), nullable=False),
        sa.Column('scheme', sa.String(length=100), nullable=False),
        sa.Column('member_number', sa.String(length=50), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('submitted_via', sa.String(length=40), nullable=True),
        sa.Column('scheme_reference', sa.String(length=100), nullable=True),
        sa.Column('responded_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('claimed_cents', sa.Integer(), nullable=False),
        sa.Column('approved_cents', sa.Integer(), nullable=True),
        sa.Column('rejection_category', sa.String(length=40), nullable=True),
        sa.Column('rejection_reason', sa.String(length=300), nullable=True),
        sa.Column('follow_up_on', sa.Date(), nullable=True),
        sa.Column('owner_id', sa.String(length=36), nullable=True),
        sa.Column('attempt', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], ),
        sa.ForeignKeyConstraint(['owner_id'], ['staff_users.id'], ),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('invoice_id')
    )
    op.create_index('ix_claims_patient_id', 'claims', ['patient_id'])
    op.create_index('ix_claims_practice_id', 'claims', ['practice_id'])
    op.create_table('tasks',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('kind', sa.String(length=40), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('detail', sa.Text(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('priority', sa.String(length=20), nullable=False),
        sa.Column('assigned_role', sa.String(length=30), nullable=False),
        sa.Column('assigned_to_id', sa.String(length=36), nullable=True),
        sa.Column('escalate_to_role', sa.String(length=30), nullable=False),
        sa.Column('due_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('escalated_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('patient_id', sa.String(length=36), nullable=True),
        sa.Column('appointment_id', sa.String(length=36), nullable=True),
        sa.Column('invoice_id', sa.String(length=36), nullable=True),
        sa.Column('related_type', sa.String(length=40), nullable=True),
        sa.Column('related_id', sa.String(length=36), nullable=True),
        sa.Column('dedupe_key', sa.String(length=150), nullable=True),
        sa.Column('completion_criteria', sa.String(length=300), nullable=False),
        sa.Column('link', sa.String(length=200), nullable=True),
        sa.Column('created_by', sa.String(length=100), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_by', sa.String(length=100), nullable=True),
        sa.Column('outcome', sa.String(length=300), nullable=True),
        sa.ForeignKeyConstraint(['appointment_id'], ['appointments.id'], ),
        sa.ForeignKeyConstraint(['assigned_to_id'], ['staff_users.id'], ),
        sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], ),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_tasks_appointment_id', 'tasks', ['appointment_id'])
    op.create_index('ix_tasks_assigned_to_id', 'tasks', ['assigned_to_id'])
    op.create_index('ix_tasks_dedupe_key', 'tasks', ['dedupe_key'])
    op.create_index('ix_tasks_patient_id', 'tasks', ['patient_id'])
    op.create_index('ix_tasks_practice_id', 'tasks', ['practice_id'])
    op.create_index('uq_tasks_open_dedupe_key', 'tasks', ['practice_id', 'dedupe_key'], unique=True, sqlite_where=sa.text("status IN ('open', 'in_progress')"), postgresql_where=sa.text("status IN ('open', 'in_progress')"))
    op.create_table('claim_events',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('claim_id', sa.String(length=36), nullable=False),
        sa.Column('event', sa.String(length=40), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('reference', sa.String(length=100), nullable=True),
        sa.Column('amount_cents', sa.Integer(), nullable=True),
        sa.Column('note', sa.Text(), nullable=False),
        sa.Column('actor', sa.String(length=100), nullable=False),
        sa.Column('actor_name', sa.String(length=200), nullable=False),
        sa.Column('at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['claim_id'], ['claims.id'], ),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_claim_events_claim_id', 'claim_events', ['claim_id'])
    op.create_index('ix_claim_events_practice_id', 'claim_events', ['practice_id'])
    op.create_table('expected_results',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('patient_id', sa.String(length=36), nullable=False),
        sa.Column('consultation_id', sa.String(length=36), nullable=True),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('description', sa.String(length=200), nullable=False),
        sa.Column('due_on', sa.Date(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('result_id', sa.String(length=36), nullable=True),
        sa.Column('created_by', sa.String(length=100), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['consultation_id'], ['consultations.id'], ),
        sa.ForeignKeyConstraint(['patient_id'], ['patients.id'], ),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.ForeignKeyConstraint(['result_id'], ['patient_results.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_expected_results_patient_id', 'expected_results', ['patient_id'])
    op.create_index('ix_expected_results_practice_id', 'expected_results', ['practice_id'])
    op.create_table('task_events',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('practice_id', sa.String(length=36), nullable=False),
        sa.Column('task_id', sa.String(length=36), nullable=False),
        sa.Column('action', sa.String(length=30), nullable=False),
        sa.Column('actor', sa.String(length=100), nullable=False),
        sa.Column('actor_name', sa.String(length=200), nullable=False),
        sa.Column('note', sa.Text(), nullable=False),
        sa.Column('at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['practice_id'], ['practices.id'], ),
        sa.ForeignKeyConstraint(['task_id'], ['tasks.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_task_events_practice_id', 'task_events', ['practice_id'])
    op.create_index('ix_task_events_task_id', 'task_events', ['task_id'])
    op.add_column('appointments', sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('appointments', sa.Column('with_nurse_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('appointments', sa.Column('ready_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('appointments', sa.Column('with_doctor_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('appointments', sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('appointments', sa.Column('delay_notified_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('appointments', sa.Column('missed_message_sent_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('appointments', sa.Column('rescheduled_from_id', sa.String(length=36), nullable=True))
    op.add_column('appointments', sa.Column('nurse_prep', sa.String(length=200), nullable=True))
    op.add_column('consultations', sa.Column('follow_up_due', sa.Date(), nullable=True))
    op.add_column('consultations', sa.Column('follow_up_invited_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('invoices', sa.Column('last_reminder_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('outbound_messages', sa.Column('title', sa.String(length=200), nullable=True))
    op.add_column('outbound_messages', sa.Column('data', sa.JSON(), nullable=True))
    op.add_column('patients', sa.Column('medical_aid_valid_until', sa.Date(), nullable=True))
    op.add_column('practices', sa.Column('opening_hours', sa.Text(), nullable=True))
    op.add_column('practices', sa.Column('directions', sa.Text(), nullable=True))
    op.add_column('practices', sa.Column('emergency_note', sa.Text(), nullable=True))
    op.add_column('tariffs', sa.Column('show_to_patients', sa.Boolean(), nullable=True, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column('tariffs', 'show_to_patients')
    op.drop_column('practices', 'emergency_note')
    op.drop_column('practices', 'directions')
    op.drop_column('practices', 'opening_hours')
    op.drop_column('patients', 'medical_aid_valid_until')
    op.drop_column('outbound_messages', 'data')
    op.drop_column('outbound_messages', 'title')
    op.drop_column('invoices', 'last_reminder_at')
    op.drop_column('consultations', 'follow_up_invited_at')
    op.drop_column('consultations', 'follow_up_due')
    op.drop_column('appointments', 'nurse_prep')
    op.drop_column('appointments', 'rescheduled_from_id')
    op.drop_column('appointments', 'missed_message_sent_at')
    op.drop_column('appointments', 'delay_notified_at')
    op.drop_column('appointments', 'completed_at')
    op.drop_column('appointments', 'with_doctor_at')
    op.drop_column('appointments', 'ready_at')
    op.drop_column('appointments', 'with_nurse_at')
    op.drop_column('appointments', 'confirmed_at')
    op.drop_index('ix_task_events_task_id', table_name='task_events')
    op.drop_index('ix_task_events_practice_id', table_name='task_events')
    op.drop_table('task_events')
    op.drop_index('ix_expected_results_practice_id', table_name='expected_results')
    op.drop_index('ix_expected_results_patient_id', table_name='expected_results')
    op.drop_table('expected_results')
    op.drop_index('ix_claim_events_practice_id', table_name='claim_events')
    op.drop_index('ix_claim_events_claim_id', table_name='claim_events')
    op.drop_table('claim_events')
    op.drop_index('uq_tasks_open_dedupe_key', table_name='tasks', sqlite_where=sa.text("status IN ('open', 'in_progress')"), postgresql_where=sa.text("status IN ('open', 'in_progress')"))
    op.drop_index('ix_tasks_practice_id', table_name='tasks')
    op.drop_index('ix_tasks_patient_id', table_name='tasks')
    op.drop_index('ix_tasks_dedupe_key', table_name='tasks')
    op.drop_index('ix_tasks_assigned_to_id', table_name='tasks')
    op.drop_index('ix_tasks_appointment_id', table_name='tasks')
    op.drop_table('tasks')
    op.drop_index('ix_claims_practice_id', table_name='claims')
    op.drop_index('ix_claims_patient_id', table_name='claims')
    op.drop_table('claims')
    op.drop_index('ix_repeat_requests_practice_id', table_name='repeat_requests')
    op.drop_index('ix_repeat_requests_patient_id', table_name='repeat_requests')
    op.drop_table('repeat_requests')
    op.drop_index('ix_referrals_practice_id', table_name='referrals')
    op.drop_index('ix_referrals_patient_id', table_name='referrals')
    op.drop_table('referrals')
    op.drop_index('ix_waitlist_offers_practice_id', table_name='waitlist_offers')
    op.drop_index('ix_waitlist_offers_entry_id', table_name='waitlist_offers')
    op.drop_table('waitlist_offers')
    op.drop_index('ix_visit_preps_token_hash', table_name='visit_preps')
    op.drop_index('ix_visit_preps_practice_id', table_name='visit_preps')
    op.drop_table('visit_preps')
    op.drop_index('ix_form_responses_practice_id', table_name='form_responses')
    op.drop_index('ix_form_responses_patient_id', table_name='form_responses')
    op.drop_index('ix_form_responses_form_id', table_name='form_responses')
    op.drop_table('form_responses')
    op.drop_index('ix_conversation_messages_practice_id', table_name='conversation_messages')
    op.drop_index('ix_conversation_messages_conversation_id', table_name='conversation_messages')
    op.drop_table('conversation_messages')
    op.drop_index('ix_benefit_checks_practice_id', table_name='benefit_checks')
    op.drop_index('ix_benefit_checks_patient_id', table_name='benefit_checks')
    op.drop_table('benefit_checks')
    op.drop_index('ix_waitlist_entries_practice_id', table_name='waitlist_entries')
    op.drop_index('ix_waitlist_entries_patient_id', table_name='waitlist_entries')
    op.drop_table('waitlist_entries')
    op.drop_index('ix_urgent_slots_practitioner_id', table_name='urgent_slots')
    op.drop_index('ix_urgent_slots_practice_id', table_name='urgent_slots')
    op.drop_table('urgent_slots')
    op.drop_index('ix_staff_devices_staff_id', table_name='staff_devices')
    op.drop_index('ix_staff_devices_practice_id', table_name='staff_devices')
    op.drop_table('staff_devices')
    op.drop_index('ix_conversations_practice_id', table_name='conversations')
    op.drop_index('ix_conversations_patient_id', table_name='conversations')
    op.drop_table('conversations')
    op.drop_index('ix_visit_types_practice_id', table_name='visit_types')
    op.drop_table('visit_types')
    op.drop_index('ix_scheme_rules_practice_id', table_name='scheme_rules')
    op.drop_table('scheme_rules')
    op.drop_index('ix_practice_forms_practice_id', table_name='practice_forms')
    op.drop_table('practice_forms')
    op.drop_table('job_runs')

# First release: design

Source: *Medical App Specification.pdf* (Dash, 22 Dec 2026), stages 1–7 and section 4.1, 4.4. This file records
the decisions; the plans in `docs/superpowers/plans/2026-12-22-s*.md` implement it.

## Decisions from Dash
- MediFlow **replaces** Healthbridge; it isn't a companion to it.
- Claims are handled **in house by each practice**. Staff send them to the scheme themselves and type in what was
  sent, the scheme's answers, benefits and payments. No claims switch, and no simulated one. Never show wording that
  suggests MediFlow sent something to a scheme.
- **Push notifications** wherever the spec says WhatsApp. No WhatsApp Business account yet.
- Online payments wait. No pay button anywhere.

## Global constraints
- Every table row has `practice_id`; every query filters on it. Another practice's id gives 404. Each section has a
  test for that.
- Role checks with `require_roles`. Reception and billing never see symptoms, examination or results. Patients reach
  only themselves and dependants (`_allowed_patient_ids` in `routers/portal.py`).
- Push and message bodies never contain clinical details, scheme rejection reasons or amounts. They say something is
  ready and where to look.
- Every state change writes `audit.record`, and `hub.notify` after commit when a staff screen shows it.
- Money is integer cents. Times are stored UTC, shown in Africa/Johannesburg. "Today" means the practice's day.
- Double taps are safe: a repeated request must not create a second row, message or payment. Use a conditional UPDATE
  or a row lock, as `consultations.sign` does.
- Clinical and coding data is never changed automatically to get a claim paid.
- Errors are plain sentences a receptionist can act on. British/South African spelling, sentence case, no em dashes.
- No new runtime dependency unless the plan names it. Works on SQLite and PostgreSQL.
- Follow the look in `design-system/mediflow-practice/MASTER.md`: reuse the classes in `web/app/globals.css` and
  components in `mobile/src/ui.tsx`. Inputs have labels; status is never colour alone.
- Tests don't depend on the time of day they run.

## Shared schema (all created by section 2, migration 0009)
Later sections use these tables. A section that finds a missing column adds one migration with the revision reserved
in its plan.

`tasks`, `task_events`, `staff_devices`, `job_runs`, `conversations`, `conversation_messages`, `claims`,
`claim_events`, `benefit_checks`, `scheme_rules`, `visit_preps`, `practice_forms`, `form_responses`,
`waitlist_entries`, `waitlist_offers`, `visit_types`, `urgent_slots`, `referrals`, `repeat_requests`,
`expected_results`, and new columns on `practices`, `patients`, `appointments`, `consultations`, `invoices`,
`tariffs`. The columns are in the section 2 plan.

## How sections meet
| Provided by | Used by | Interface |
|---|---|---|
| 2 | all | `tasks.open_task`, `tasks.close_tasks`, `notify_patient`, `notify_staff`, `jobs.JOBS` |
| 3 | 4, 5 | `claims.latest_benefit_check(db, patient_id)`, `claims.estimate(db, patient, amount_cents)` |
| 3 | 6 | `claims.portal_status(claim) -> str`, billing rules in `billing.awaiting_medical_aid` |
| 4 | 5 | `readiness.readiness(db, appt) -> Readiness` |
| 7 | 6 | `conversations.start(db, patient, topic, body, ...)` |

## Not in this release
Automatic claims, WhatsApp, SMS, online payment, AI notes, authorisation tracking, practice-made automation rules,
offline use, analytics (phase 2 and 3 in the task list).

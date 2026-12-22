# Section 5: Arrival and consultation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Everyone sees what is holding a patient up, and the doctor finishes the visit from one screen.
**Architecture:** Stage times are stamped in one function; blockers combine readiness (section 4), tasks (2) and claims data (3).
**Tech Stack:** FastAPI, SQLAlchemy, Alembic, Next.js, Expo (existing)
**Spec:** docs/superpowers/specs/2026-12-22-first-release-design.md (its global constraints apply in full)
**Migration revision reserved:** 0013 (only if a column is missing)

## Review Focus
- The same consultation open on two devices with autosave: the older one must not overwrite the newer.
- Autosave after signing, or when the sign-in has expired: typed text isn't lost silently.
- QR scanned on the wrong day, twice, or by a patient with two visits today.
- Patient sent back to the waiting room: the wait clock and stage times stay sensible.
- Doctor runs late for ten people: each patient gets one delay message, not one a minute.

Every task: write the failing tests named below first, watch them fail, implement, run them, commit.

### Task 1: Stage times and waiting report (5.4)
`visit_flow.stamp(appt, status)` sets with_nurse_at, ready_at, with_doctor_at, completed_at first time only; used everywhere status changes. `GET /reports/waiting?from&to`:
average and longest wait to nurse and doctor, per doctor and hour. Shown on the manager's reports. nurse_prep: reception or doctor writes what to prepare; check-in pushes to nurses.
- [ ] Tests: each path, send-back, walk-in, no nurse, visits from before this update skipped.

### Task 2: QR check-in (5.1)
Reception prints a poster from `web/app/checkin-poster` with a QR to `/portal?checkin=<signed practice code>`. Signed-in patients are checked in for today's visit (choose if several);
others sign in or type the code. App: "Scan the QR code at reception" using the already installed camera module only if it supports barcodes; otherwise the phone's camera opens the web page.
QR drawn by a small dependency-free encoder or `qrcode` in web only (allowed new dependency).
- [ ] Tests: wrong code, no visit today, twice, two visits. Decode the rendered QR in a test to prove it scans.

### Task 3: What is holding them up (5.2, 5.3)
`GET /appointments/{id}/blockers` and included in the day list as `holding_up: str | null`: payment due, aid not verified, forms missing, vitals not done, doctor busy, waiting for bill.
`services.estimate_wait` counts only patients ahead for the same doctor and adds the remaining time of the current visit. Patient's phone and portal show place and minutes. Job `delays`: when the
estimated start is 20+ minutes late, one push per visit to patients due in the next two hours ("running about 30 minutes late").
- [ ] Tests for each blocker, estimate per doctor, single delay message.

### Task 4: One consultation screen (5.5)
`GET /patients/{id}/clinical-summary` (clinicians): last 5 visits with diagnoses, current and past medicines, allergies, conditions, latest results with flags, documents, benefits. Panel beside the notes,
collapsible on tablet; "Use again" copies a past medicine into the prescription. Warn when a medicine name matches a recorded allergy (reuse mobile/src/allergies.ts logic on web).

### Task 5: Autosave (5.8)
`PATCH /consultations/{id}` takes `autosave: bool` and `base_version`. Autosave writes the draft without a ConsultationVersion row every time (one per 10 minutes at most) and returns 409 when base_version is old;
the screen then shows both texts and lets the doctor choose. Saves 3 s after typing stops. Unsent text is kept in memory and the page warns before closing; no clinical text in localStorage. Signed records never autosave.
- [ ] Tests: stale version, signed, nurse fields, no version flood.

### Task 6: Referrals and follow-up tasks (5.6, 5.7)
Referral letter drafted from the visit (template, editable), print page `web/app/referral/[id]` with HPCSA details; issue sets follow_up_on. Signing with follow_up opens a task for reception
`follow_up:{consultation}` with the due date parsed from the FOLLOW_UPS options into consultation.follow_up_due; free text goes to the task as written. Doctors can add their own task from the screen.
- [ ] Tests: every FOLLOW_UPS option parses; re-sign or amend doesn't duplicate.

### Task 7: Screens and seed
Reception, consult and app equivalents (autosave, summary, wait). Build, typecheck, walk the full visit in browsers for reception, nurse, doctor and patient, look at the screenshots.

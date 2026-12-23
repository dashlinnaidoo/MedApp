# MediFlow Practice

Practice management for South African private practices. It covers patient registration,
appointments and the live waiting room, doctor consultations, invoicing and payments, and a
patient app for iPhone and Android. Patients without a smartphone are fully supported.

This is the complete **Phase 1 (MVP)** from the project specification. The
[launch plan](docs/LAUNCH.md) lists what's still needed before real patients use it, and what
Phase 2 adds.

| Folder | What it is | Tech |
|---|---|---|
| `api/` | Backend API and database | Python, FastAPI, PostgreSQL |
| `web/` | Practice app for staff, waiting-room kiosk, patient web portal | TypeScript, Next.js |
| `mobile/` | Patient app for the App Store and Google Play | TypeScript, React Native (Expo) |
| `design-system/` | Design tokens and rules from UI UX Pro Max ([MASTER.md](design-system/mediflow-practice/MASTER.md)) | |
| `docs/` | [Technology choices](docs/ARCHITECTURE.md), [testing on a phone](docs/TESTING_ON_A_PHONE.md), [launch plan](docs/LAUNCH.md) | |

## A visit, step by step

1. **Before the visit.** The patient gets ready in the app, on the website, or from the link in the booking message
   (it asks for the date of birth): details, medical aid card, the practice's forms, privacy consent and the cost.
   Reception's **Getting ready for visits** lists what is still missing for the next three days, and can send the
   link again or do the steps together. Reception checks the medical aid against the card photo and presses Verify.
   Changing any medical aid detail later clears the check.
2. **Reminders.** The patient gets a reminder a week before and a day before, each with an "add to calendar" link
   (the calendar file also sets its own alerts a day and two hours before). Reminders go out by themselves
   while the API is running; nothing needs to be scheduled.
3. **Arriving.** The patient presses **I'm here** in the app or patient website, or checks in at reception or the kiosk.
4. **The nurse.** On the waiting room list, the nurse presses **Call in**. The patient's phone shows "It's your turn,
   please go to Room 2". The nurse records vitals and presses **Vitals done: send to the doctor**. The patient
   shows as **Ready for doctor** on every screen.
5. **The doctor.** The doctor presses **Call in**, then **Consult**, and sees the nurse's vitals, recent results and
   scans. The doctor writes the consultation notes, diagnosis and treatment, chooses how to bill (medical aid,
   patient pays, or no charge, with a note for reception), and scans the paper prescription and sick note into
   **Scans from this visit**.
6. **Sign and finish.** The patient gets a message that their visit summary is ready, and reads it in the app or
   patient website. The doctor can write the summary or let it be made from the visit.
7. **Billing.** Reception's **Seen today: notes and billing** list shows the doctor's notes and billing instructions.
   Reception sends the claim to the scheme the way the practice always has, then presses **Mark claim as sent**
   (or **Bill the patient**). MediFlow doesn't send claims. The **Claims** page checks each claim before it goes,
   then follows it until it is paid: the scheme's answer, payments, rejections, short payments and what to do next.

## What it does

**Tasks** (practice web app, and the phone app for doctors and nurses)
- One list of what needs doing, grouped by the kind of work: results to review, bookings to move, medical
  aids to verify, and tasks people add. Each person sees their role's work; clinical tasks show only to
  doctors and nurses
- Most tasks open and close by themselves with the work. Overdue ones move up and go to the practice manager
  (clinical ones to the doctors), with a notification on their phones
- **Tasks and history** on the day sheet shows what is still to do for a visit and who did what
- **Messages to print** lists messages for patients who have no phone

**Reception**
- Today's list and live waiting room, updating on every screen as patients move through
- Book from doctors' open slots, phone bookings, walk-ins, no-shows
- South African public holidays, doctors' days off and practice closures can't be booked; patients already
  booked at those times are listed under **Bookings to move**
- Each kind of visit has its own length and price. Times doctors keep for urgent visits show only to staff
- A waiting list: a time that opens up is offered to one patient at a time, who has 30 minutes to take it
- Register patients (with duplicate warnings and POPIA consent) and their dependants
- Waiting-room kiosk: patients check in with their booking code or ID number

**Doctors and nurses**
- Consultation screen: vitals, symptoms, examination, ICD-10 diagnosis search, treatment,
  prescriptions, sick-note days, billing items
- Nurses record vitals and symptoms; only doctors diagnose, prescribe and sign
- Every change is versioned. Changing a signed record needs a reason.
- Patient medical timeline with allergy alerts
- **My calendar** (website and phone app): the doctor sets working days and hours, adds days off and
  chooses whether to work on public holidays
- Printable consultation summary, prescription (Medicines Act reg 33) and medical certificate (HPCSA
  rule 16: fitness for work, and the illness shown only with the patient's consent)

**Scanned documents** (practice web app, phone app and patient portal)
- Scan prescriptions (e.g. from a specialist) and sick notes with a tablet or phone camera, or
  upload a photo or PDF from a desktop scanner
- Scan a medical aid card from "Update my details" (patients) or "Edit details" (staff): the scheme,
  plan, member number and dependant code fill in for a person to check before saving. Reading the
  card uses Claude and needs `ANTHROPIC_API_KEY` in `api/.env`; without it the photo is still saved
  and the details are typed. The card photo is sent to Anthropic, so mention this in the practice's
  privacy notice, or set `CARD_READER=off`
- Sick notes record the days off work, so reception can print or download a copy whenever the
  patient or their employer asks, and patients can send it to their employer from the phone app
- Reception can scan a prescription but only doctors and nurses open it; billing staff see only
  medical aid cards. Every view is audited, and removing a scan needs a reason and keeps the file

**Blood and radiology results** (practice web app, phone app and patient portal)
- Capture blood results by panel (FBC, U&E, LFT, lipogram, HbA1c, thyroid, iron, PSA, HIV and more):
  type only the numbers, units and typical adult reference ranges fill in (sex-specific where it
  matters), and each value is flagged high, low or critical. Ranges can be changed to match the lab
- Radiology reports with dropdowns for the type of scan, part of the body and side, plus the
  impression, full report and an optional scan or PDF of the report
- Trend chart for any test over time, with the normal range shaded
- Results a nurse captures wait for a doctor to review. Patients only see a result after a doctor
  shares it with a plain-language message; the SMS only says results are ready, never the values

**Billing**
- Signing a consultation creates a draft invoice from the practice price list. If the doctor typed
  the procedures without codes, reception or billing adds the price list items
- Approve, void, record payments (card, cash, EFT, medical aid), with protection against
  duplicate payments and overpayments
- Estimated medical aid and patient portions, kept separate from confirmed claim results
- A Claims page: checks before sending, benefit checks, scheme answers, one scheme payment across several
  claims, short payments, reminders to follow up, and receipts. Staff send claims to the scheme themselves
- Daily cash-up and outstanding accounts by age
- The date by which each medical aid claim must be sent (four months from the date of service)

**Practice manager**
- Practice details (address, practice number, VAT number) and each clinician's HPCSA or SANC number
  and qualification, which print on prescriptions and medical certificates as South African law requires
- Kinds of visit, the forms patients fill in beforehand, and the documents each medical aid asks for
- Add and deactivate staff, set roles and any doctor's calendar, and close the whole practice for a day
- Two-step sign-in with an authenticator app for any staff member, which the practice can require. The manager can
  reset it for a colleague who lost their phone

**Phone app** starts by asking "patient" or "doctor or nurse"
- Doctors and nurses: today's appointments, the live waiting room, patient summaries with
  allergies and recent visits, and calling the next patient in

**Patients** (phone app and web portal)
- Sign in with a one-time code that arrives as a phone notification (or SMS), so there's no
  password to remember
- Book from real open times, cancel, and book for children or elderly family
- See their account balance
- Scan their medical aid card, scripts and sick notes, and share a sick note with an employer
- **Messages** has two parts. In *Conversations* a patient asks the practice a question: opening hours, prices,
  directions, open times and what they owe are answered straight away, and everything else waits for a person.
  Medical questions go only to nurses and doctors, and possible emergencies get the emergency numbers at once.
  *Notices* keeps everything the practice sent, even when the notification was missed
- Messages go by app, SMS, WhatsApp, email, a caregiver's phone, or a printed card for
  patients with no phone

## Run it on your computer (Windows)

You need **Python 3.12+** ([python.org](https://www.python.org/downloads/)) and
**Node.js 22+** ([nodejs.org](https://nodejs.org/)). Docker is optional.

Open three PowerShell windows in the project folder.

**Window 1: the API**
```powershell
cd api
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
python -m app.seed
uvicorn app.main:app --reload --host 0.0.0.0
```
`python -m app.seed` creates the demo practice, Jacaranda Family Practice, with made-up patients
and a busy day already under way. Run `python -m app.seed --reset` at any time to wipe the demo
data and start again (do this once after updating from an older version). Without a `.env` file the
API uses a local SQLite file, which is fine for trying it out. To use PostgreSQL instead, see
[Using PostgreSQL](#using-postgresql). API docs open at http://localhost:8000/docs.

**Window 2: the practice web app**
```powershell
cd web
copy .env.example .env.local
npm install
npm run dev
```
Open http://localhost:3000 and sign in. The full list of demo logins, and what to try with each,
is in [docs/DEMO_LOGINS.md](docs/DEMO_LOGINS.md). Every staff account uses the password `1234`:

| Role | Email | Name |
|---|---|---|
| Reception | reception@demo.test | Thandi Mokoena |
| Doctor | doctor@demo.test | Dr Priya Patel |
| Doctor | doctor2@demo.test | Dr Sipho Dlamini |
| Nurse | nurse@demo.test | Sister Anna van Wyk |
| Billing | billing@demo.test | Lerato Khumalo |
| Practice manager | manager@demo.test | Johan Botha |

Patients sign in with a cellphone number on the phone app or at http://localhost:3000/portal.
In development the 6-digit code is shown on screen (and as a phone notification), so no SMS is needed:
`082 000 0001` Sarah Naidoo (also books for her daughter Lily), `082 000 0003` Thabo Nkosi,
`082 000 0004` Maria Fourie, `082 000 0005` Nomsa Zulu, `082 000 0006` Joseph Mahlangu.

**Window 3: the patient app.** See [docs/TESTING_ON_A_PHONE.md](docs/TESTING_ON_A_PHONE.md).

### Design
The look follows the guidance in Anthropic's public
[frontend-design skill](https://github.com/anthropics/skills/tree/main/skills/frontend-design):
one committed direction instead of a generic template. The typeface is Atkinson Hyperlegible, made
by the Braille Institute for low-vision readers. Jacaranda purple is the only bold colour, used for
actions and the patient's check-in code ticket. Status colours carry meaning only: amber waiting,
blue with a clinician, green seen, red alerts. The phone app (`mobile/src/ui.tsx`) and the web app
(`web/app/globals.css`) share the same palette.

### Timed jobs
Reminders, overdue tasks, the task check and the visits to get ready run by themselves every 15 minutes inside the
API, and the waiting list every minute. With several
servers, each job runs on one of them. The last run and any error are in the `job_runs` table. Set
`RUN_JOBS=false` to turn this off. To run one straight away:
```powershell
cd api; .venv\Scripts\activate; python -m app.jobs reminders     # or: all
```
If you scheduled this command yourself before, you can delete that schedule.

## Using PostgreSQL
```powershell
docker compose up -d db
cd api
copy .env.example .env      # then uncomment the DATABASE_URL line
alembic upgrade head        # creates the tables
python -m app.seed
```
Schema changes are made with Alembic: change `app/models.py`, then
`alembic revision --autogenerate -m "what changed"` and `alembic upgrade head`.

## Tests
```powershell
cd api; pytest                  # roles, data separation, tasks, messages, timed jobs, consultations, billing, booking, days off, reminders, documents, full visit walkthroughs
cd web; npm run build
cd mobile; npm run typecheck
```
GitHub Actions runs all of these on every push, including the API tests on PostgreSQL.

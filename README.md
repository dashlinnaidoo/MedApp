# MediFlow Practice

Practice management for South African private practices: patient registration, appointments,
a live waiting-room queue, and a patient app, with medical aid claims and billing to follow.

This is the **Phase 1 MVP foundation** from the project specification.

| Folder | What it is | Tech |
|---|---|---|
| `api/` | Backend API | Python, FastAPI, PostgreSQL |
| `web/` | Practice app for staff, waiting-room kiosk, patient web portal | TypeScript, Next.js |
| `mobile/` | Patient app for the App Store and Google Play | TypeScript, React Native (Expo) |
| `docs/` | [Technology choices](docs/ARCHITECTURE.md) and [launch plan](docs/LAUNCH.md) | |

## What works today
- Staff sign-in with roles (doctor, nurse, receptionist, billing, manager, admin) and optional MFA
- Patient registration by reception or by the patient, with duplicate detection and POPIA consent
- Dependants (children, elderly family) managed from a parent or caregiver's account
- Appointments, walk-ins, and a live waiting-room queue with estimated waits
- Kiosk check-in with a booking code or ID number, so no phone is needed
- Patient app and web portal: SMS-code sign-in, view, book and cancel appointments
- Messages routed by each patient's preference: app, SMS, WhatsApp, email, a caregiver, or printed card
- Audit log of every view and change to patient records

## Run it locally

You need Python 3.12+, Node.js 22+, and Docker (for PostgreSQL).

```bash
# 1. Database + API
docker compose up -d db redis
cd api
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env
python -m app.seed          # demo practice with made-up patients; prints the practice id
uvicorn app.main:app --reload
# API docs: http://localhost:8000/docs

# 2. Practice web app (new terminal)
cd web
cp .env.example .env.local  # paste the practice id from the seed step
npm install
npm run dev                 # http://localhost:3000  (reception@demo.test / demo-password-123)

# 3. Patient app (new terminal)
cd mobile
cp .env.example .env        # your computer's LAN IP + the practice id
npm install
npx expo start              # scan the QR code with the Expo Go app on your phone
```

Without Docker, the API falls back to a local SQLite file, which is fine for a quick look.

## Tests
```bash
cd api && pytest      # 14 tests: roles, practice data separation, kiosk, SMS sign-in, dependants
cd web && npm run build
cd mobile && npm run typecheck
```

## Next steps (Phase 1 remaining)
1. Consultation notes with ICD-10 codes and version history
2. Invoicing and payment tracking, daily cash-up
3. Practitioner calendars and real slot availability
4. Background jobs for reminders (Redis queue) and a real SMS provider
5. Alembic migrations and PostgreSQL row-level security

See [docs/LAUNCH.md](docs/LAUNCH.md) for deployment and app store steps.

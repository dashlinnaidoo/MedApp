# Architecture and technology choices

MediFlow has three parts that all talk to one API:

```
 Patient phone app (iOS/Android)  ─┐
 Patient web portal (any browser) ─┤
 Practice web app (reception,     ─┼──►  API (FastAPI)  ──►  PostgreSQL
   doctors, nurses, billing)       │         │                (timed jobs run inside the API)
 Waiting-room kiosk (tablet)      ─┘         └──►  SMS / WhatsApp / email / claims switch
```

## Why these languages and frameworks

### Backend: Python with FastAPI
- **Python** has the strongest libraries for the AI features in Phase 3 (transcription,
  note drafting, document reading), so the core and the AI work share one language.
- **FastAPI** checks every request against typed models (Pydantic), which catches bad data
  before it reaches patient records, and it generates live API docs at `/docs` for free.
- It handles WebSockets natively, which the live waiting-room queue needs.
- It is quick to learn and widely used, so hiring help later is easy.

*Alternative considered:* Node.js/TypeScript (NestJS) would let one language run everywhere.
We chose Python because the AI and data work in later phases is much easier in Python.

### Database: PostgreSQL
- Medical and billing data is highly relational (patients → appointments → consultations →
  invoices → claims), which suits a relational database with strict constraints and transactions.
- Every row carries `practice_id`. In production, PostgreSQL row-level security adds a second
  wall between practices.
- It is available as a managed service in South African cloud regions (AWS Cape Town,
  Azure Johannesburg), which helps with POPIA.

### Practice app and patient web portal: TypeScript with Next.js (React)
- **TypeScript** catches mistakes before they run, which matters for clinical and billing screens.
- **React** is the most widely used UI library, so components, developers and help are easy to find.
- **Next.js** serves both the staff screens and the patient web portal from one project.

### Patient phone app: TypeScript with React Native (Expo)
- One codebase builds **both the iPhone and Android apps** for the App Store and Google Play.
- It uses React and TypeScript, the same as the web app, so the API code and skills carry over.
- **Expo's EAS** service builds and submits the store apps from the cloud, so you don't need
  a Mac to publish to the App Store.
- Over-the-air updates let you fix bugs without waiting for app store review.

*Alternative considered:* Flutter (Dart) gives very smooth apps, but adds a second language
and you would rebuild UI pieces already written in React.

## Patients without smartphones

Spec section 4.6 says the patient side must work for elderly patients too. Not everyone has a
smartphone, so the app is never the only way in. Each patient has a **contact channel**:

| Channel | Who it's for | What happens |
|---|---|---|
| `app` | Smartphone users | Push and in-app messages |
| `sms` | Any basic cellphone | Booking code and reminders by SMS |
| `whatsapp` | WhatsApp users | Messages through WhatsApp Business |
| `email` | Email users | Email |
| `proxy` | Elderly, children, people who need help | Messages go to a caregiver or next of kin |
| `in_person` | No phone at all | Nothing sent; reception prints an appointment card |

What's built so far:
- **Reception-assisted registration** (`/patients/new`): staff capture everything, record
  POPIA consent, and the system warns about duplicate profiles.
- **Phone-call and walk-in bookings**: walk-ins go straight into the queue.
- **Waiting-room kiosk** (`/kiosk`): check in with the 6-character code from an SMS or printed
  card, or with ID number and date of birth. Nothing needed in hand.
- **SMS sign-in codes** instead of passwords, so a basic phone or a family member's device works.
- **Dependants**: a parent or caregiver can book for children or elderly family from their phone.
- **Web portal** (`/portal`) for people who don't want to install an app.
- Sensitive medical details are never put in SMS or WhatsApp messages.

Planned: USSD menus (e.g. `*120*...#`) for booking on any phone without data, through an SMS
or USSD provider; printable statements and documents at reception.

## Security built in from the start (spec section 9)
- Role-based access: each endpoint lists the roles allowed (`app/security.py`).
- Data separation between practices on every query; tests check it.
- Audit log of every view and change to patient records (`audit_log` table).
- Staff tokens expire after 30 minutes; authenticator-app (TOTP) MFA for staff, which a practice can require.
- Tries at passwords, codes and check-in details are counted and limited (`app/limits.py`).
- With `ENVIRONMENT=production` the API refuses to start with demo settings (`app/startup.py`).
- Clinical records are versioned; signed records can only be amended by a doctor, with a reason.
- Receptionists and billing staff cannot open clinical notes.
- Patient sign-in codes are hashed, expire after 10 minutes and lock after 5 wrong tries.
- Only made-up demo data in development (`python -m app.seed`).

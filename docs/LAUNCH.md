# Launch plan

## 1. Before any real patient data
- [ ] Register the practice/company's Information Officer with the Information Regulator (POPIA).
- [ ] Sign operator (data processing) agreements with every vendor: cloud host, SMS, WhatsApp, payments.
- [x] Alembic migrations (`api/migrations`); the API container runs them on start.
- [x] Two-step sign-in for staff, required when `REQUIRE_STAFF_MFA=true`.
- [x] Limits on guessing passwords, sign-in codes and check-in details.
- [ ] Set the production settings below.
- [ ] **Still open:** turn on PostgreSQL row-level security on `practice_id`. Today only the API's own
  queries keep practices apart.
- [ ] **Still open:** an independent penetration test, and a legal / clinical governance review.
- [ ] **Still open:** an SMS provider (section 5). Without one, a patient who doesn't have the app can't
  get a sign-in code in production.
- [ ] **Still open:** authenticator keys are stored as plain text in the database, so encrypt the disk and
  limit who can read backups.
- [ ] **Still open:** how long the answer to "send me a code" takes can hint at whether a number belongs to
  a patient, because a real code takes longer to send. Ask the penetration tester to look at it.
- [ ] Consider a managed identity provider.

### Production settings
Set `ENVIRONMENT=production`. The API then refuses to start, and says what to change, unless:

| Setting | Needed |
|---|---|
| `JWT_SECRET` | A long random secret of your own, 32 characters or more |
| `DATABASE_URL` | PostgreSQL, not SQLite |
| `CORS_ALLOW_LAN` | `false`, with the website's https address in `CORS_ORIGINS` |
| `REQUIRE_STAFF_MFA` | `true` |

Use it for staging too. Sign-in codes are then never shown on screen or written to the log, and the demo
people can't be added.

Also set `TRUSTED_PROXIES` to the number of load balancers or proxies in front of the API (usually `1` on AWS
or Azure). With `0`, everybody seems to come from the load balancer's address and shares one limit. With a
number that is too high, visitors can pretend to be at another address. Start uvicorn with
`--no-proxy-headers`, as the Dockerfile does.

### Guessing limits
| What | Limit |
|---|---|
| Staff sign-in | 5 wrong tries for an account and 50 for an internet address in 15 minutes. An address the account signed in from in the last 30 days has 5 tries of its own, so a stranger can't lock reception out |
| Asking for a patient code | 3 in 15 minutes and 10 a day for a number |
| Typing a patient code | 5 tries for a code, 15 in 15 minutes for a number |
| Kiosk check-in | 10 wrong in 5 minutes for an internet address |

Someone who lost their phone asks the practice manager, who presses **Reset two-step sign-in** under *Practice
and staff*. If the only manager lost theirs, check who is asking and run
`python -m app.reset_mfa their@email` on the server.

## 2. Hosting (South African region)
Recommended: **AWS Cape Town (af-south-1)** or **Azure South Africa North (Johannesburg)**.
- API: container service (AWS ECS Fargate / Azure Container Apps) using `api/Dockerfile`.
- Database: managed PostgreSQL (AWS RDS / Azure Database for PostgreSQL) with encryption,
  automatic backups and point-in-time restore. Test a restore before launch.
- Redis: managed (ElastiCache / Azure Cache for Redis).
- Web app: the same container platform (Next.js `standalone` output), or Vercel if data
  residency of the frontend is not a concern (no patient data is stored there).
- Documents: encrypted S3 / Azure Blob storage.
- Set up `staging` and `production` as separate environments.

## 3. App stores (patient app)
1. Create an **Apple Developer** account (organisation, needs a D-U-N-S number) and a
   **Google Play Console** account.
2. `npm install -g eas-cli`, then in `mobile/`: `eas login` and `eas init`.
3. Build: `eas build --platform all --profile production`.
4. Submit: `eas submit --platform ios` and `eas submit --platform android`.
5. Store review for medical apps asks for a privacy policy URL, a description of the health
   data you collect, and a demo login for the reviewer. Prepare these early.
6. Use TestFlight (iOS) and Internal testing (Android) for the pilot practice first.

## 4. Pilot
- One friendly practice, 1 to 2 months.
- Measure against the spec's section 14 targets (registration time, waiting time, no-shows).
- Weekly feedback sessions with reception and doctors.

## 5. Not built yet (needs outside providers)
These need contracts and API keys from third parties, so they are stubbed and ready to plug in:
- **Medical aid claims and eligibility checks**: claims switch (e.g. Healthbridge or MediSwitch).
  Today, billing staff track claim status by hand on each invoice.
- **Real SMS / WhatsApp sending**: `api/app/notifications.py` prints messages in development.
  Connect an SMS provider (e.g. Clickatell or BulkSMS) and WhatsApp Business there.
- **Push notifications**: run `eas init` in `mobile/` (adds the project id), and set up push
  credentials (Firebase for Android, an APNs key for iOS) with `eas credentials`. The API sends
  patients' messages and sign-in codes, and staff's urgent and overdue tasks, by push to phones that signed in
  before (`PUSH_PROVIDER=expo`).
- **Online card payments**: payment gateway (e.g. PayFast, Yoco or Peach Payments).
- **Full ICD-10 list**: the app ships with common GP codes. Load the full SA ICD-10 Master
  Industry Table with `app.icd10.load_csv`.
- **Your real tariffs**: replace the demo prices under *Billing* (API: `PUT /tariffs/{code}`).

## 6. Phase 2 prerequisites (start now, they take time)
- Commercial talks with a claims switch (e.g. Healthbridge or MediSwitch).
- Payment gateway account (e.g. PayFast, Yoco or Peach Payments).
- WhatsApp Business API access and approved message templates.

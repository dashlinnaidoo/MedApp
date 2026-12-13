# Launch plan

## 1. Before any real patient data
- [ ] Register the practice/company's Information Officer with the Information Regulator (POPIA).
- [ ] Sign operator (data processing) agreements with every vendor: cloud host, SMS, WhatsApp, payments.
- [ ] Replace `create_all` with Alembic migrations.
- [ ] Turn on PostgreSQL row-level security on `practice_id`.
- [ ] Make MFA compulsory for staff; consider a managed identity provider.
- [ ] Rate-limit the kiosk check-in and patient sign-in endpoints.
- [ ] Independent penetration test and a legal / clinical governance review.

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

## 5. Phase 2 prerequisites (start now, they take time)
- Commercial talks with a claims switch (e.g. Healthbridge or MediSwitch).
- Payment gateway account (e.g. PayFast, Yoco or Peach Payments).
- WhatsApp Business API access and approved message templates.

# Demo logins

Run `python -m app.seed --reset` in the `api` folder to load (or restart) the demo practice,
**Jacaranda Family Practice**. All people and numbers are made up.

## Staff (web app at http://localhost:3000, doctors and nurses also on the phone app)

Password for every staff account: `1234`

| Role | Email | Name | What to try |
|---|---|---|---|
| Reception | reception@demo.test | Thandi Mokoena | *Today*: check in Lily or Pieter, mark a no-show. *Book a visit* for a walk-in. *Patients*: register a patient with no phone, or a child under a parent. Open the *Check-in kiosk*. *Tasks*: move Nomsa's booking, check Joseph's medical aid, print Pieter's message. *Messages*: answer Sarah's question about Lily. |
| Doctor | doctor@demo.test | Dr Priya Patel | Consult Sarah Naidoo (waiting, penicillin allergy): vitals, ICD-10 search, prescription, sick note, billing items, sign, then print the script and sick note. Also works on the phone app. |
| Doctor | doctor2@demo.test | Dr Sipho Dlamini | Consult Thabo Nkosi (waiting). Works weekday mornings and Saturdays. |
| Nurse | nurse@demo.test | Sister Anna van Wyk | Joseph Mahlangu is with the nurse: record his blood pressure and glucose. Nurses can't diagnose or sign. *Messages*: answer Maria about her inhaler. |
| Billing | billing@demo.test | Lerato Khumalo | *To approve*: Nomsa's draft invoice. *Outstanding*: record a payment, see the rejected claim. *Cash-up and reports*. |
| Practice manager | manager@demo.test | Johan Botha | Everything above plus *Staff and hours*: add staff, set doctors' working hours, write the answers patients get in *Messages*. |

## Patients (phone app, or http://localhost:3000/portal)

In development no SMS is sent: the code appears on screen and as a notification on the phone.

| Cellphone | Patient | Notes |
|---|---|---|
| 082 000 0001 | Sarah Naidoo | Medical aid, books for her daughter Lily, has a visit next week |
| 082 000 0003 | Thabo Nkosi | Prefers SMS, in the waiting room today |
| 082 000 0004 | Maria Fourie | Asthma, seen and paid today |
| 082 000 0005 | Nomsa Zulu | Seen today, missed a visit earlier this week |
| 082 000 0006 | Joseph Mahlangu | Seeing the doctor today (vitals done). Messages go to his daughter Grace |

## Patients without their own sign-in

| Patient | How they get care |
|---|---|
| Pieter Smit | Checks in at the kiosk with ID `6103080000087` and birth date `1961-03-08`, or with the check-in code on today's day sheet. |
| Lily Naidoo | A child on her mother Sarah's account. |

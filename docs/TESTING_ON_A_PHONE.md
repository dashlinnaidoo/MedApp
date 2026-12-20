# Testing the patient app on your phone

You can run the app on your own iPhone or Android phone straight away with **Expo Go**. You
don't need an Apple or Google developer account for this.

## 1. Get the API running and reachable from your phone

Your phone and computer must be on the **same Wi-Fi network**.

1. Start the API so other devices can reach it (note `--host 0.0.0.0`):
   ```powershell
   cd api
   .venv\Scripts\activate
   uvicorn app.main:app --reload --host 0.0.0.0
   ```
2. If Windows asks whether Python may use the network, tick **Private networks** and click **Allow**.
3. Find your computer's address: run `ipconfig` and copy the **IPv4 Address** of your Wi-Fi
   adapter, for example `192.168.0.10`.
4. Check it works: on your phone's browser, open `http://192.168.0.10:8000/health`.
   You should see `{"status":"ok"}`. If not, see *Troubleshooting* below.

## 2. Start the app

```powershell
cd mobile
copy .env.example .env
notepad .env        # set EXPO_PUBLIC_API_URL=http://YOUR-IP:8000
npm install
npx expo start
```
A QR code appears in the terminal.

## 3. Open it on the phone

1. Install **Expo Go** from the App Store or Google Play.
2. **iPhone:** scan the QR code with the Camera app. **Android:** scan it from inside Expo Go.
3. The MediFlow app opens and asks **"I'm a patient"** or **"I'm a doctor or nurse"**.

**As a patient**
1. Allow notifications when asked.
2. Enter the demo patient number **082 000 0001** and tap *Send me a code*.
3. The 6-digit code pops up as a **notification** on the phone and fills itself in. Tap *Sign in*.
   (It's also printed in the API window, in case notifications are turned off.)
4. You're Sarah Naidoo. The purple ticket shows your next visit and its check-in code.
5. Tap *Book*, choose *Lily* (Sarah's daughter) or yourself, a doctor, a day and a time. It appears
   in the practice web app at http://localhost:3000/reception straight away.
6. Try *Cancel* on a visit, *My details* to change your medical aid, and the account balance.
   Other patients: `082 000 0003` Thabo, `082 000 0004` Maria, `082 000 0005` Nomsa, `082 000 0006` Joseph.

**As a doctor or nurse**
1. Sign in with `doctor@demo.test` (Dr Priya Patel), `doctor2@demo.test` (Dr Sipho Dlamini) or
   `nurse@demo.test` (Sister Anna van Wyk). The password is `1234`.
2. You see the patient flow (still to arrive, waiting, with nurse, with doctor, seen), the live
   waiting room and your appointments. Check a patient in on the web app and watch them appear.
3. Tap a patient for their allergies, chronic conditions and recent visits.
4. Tap *Open consultation*. A doctor records vitals, symptoms, examination, ICD-10 diagnoses,
   prescriptions, sick note days, follow-up and billing items, then signs. A nurse records vitals
   and symptoms. Signing sends a draft invoice to billing.

**Scanning documents.** As a patient, tap **My documents** and scan your medical aid card (front,
then back), a prescription or a sick note. The phone asks for camera access the first time, then
lets you crop the photo so it reads like a scan. **Send a copy** on a sick note opens the phone's
share sheet (WhatsApp, email and so on), which is how a patient sends it to their employer. As a
doctor or nurse, open a patient and use **Scan a document**. Camera, cropping and sharing all work
in Expo Go.

To switch between patient and doctor, sign out; the app goes back to the first screen.

### How the sign-in code notification works
- **While developing** (the API's `SMS_PROVIDER=console`), the API sends the code back to the app,
  which shows it as a notification on the same phone. This works in Expo Go.
- **In the real app**, after a patient's first sign-in the phone is registered for push
  notifications, and every later code arrives as a push notification from the server. A phone
  that hasn't signed in before gets the code by SMS, so a stranger can't get a code just by typing
  someone else's number. Remote push needs a development or store build (Expo Go on Android
  can't receive remote push) and a project id from `eas init`.

Code changes reload on the phone automatically when you save.

## Test the kiosk and patient web portal on a tablet or phone

1. In `web/.env.local`, set `NEXT_PUBLIC_API_URL=http://YOUR-IP:8000`.
2. In `api/.env` (copy it from `.env.example` if you haven't), add your address to
   `CORS_ORIGINS`, for example `CORS_ORIGINS=http://localhost:3000,http://192.168.0.10:3000`.
   Restart the API.
3. Restart `npm run dev`, then on the tablet open `http://YOUR-IP:3000/kiosk` or `/portal`.

## Troubleshooting

| Problem | Fix |
|---|---|
| Phone app says "Failed to connect to 192.168.x.x:8000", or the phone can't open `/health` | `start-all.bat` now writes this computer's current Wi-Fi address into `mobile\.env` every time, so close everything and run it again. Run `scripts\allow-phone-access.bat` once to let phones through Windows Firewall. Check both devices are on the same Wi-Fi. Some office or guest Wi-Fi blocks devices from seeing each other; use your phone's hotspot instead. |
| QR code doesn't connect | Run `npx expo start --tunnel`. The API still needs to be reachable as above. |
| Expo Go says the project's SDK version isn't supported | Update Expo Go from the store. If it still doesn't match, make a development build: `npx eas-cli build --profile development --platform android` and install that instead. |
| "Code is wrong or has expired" | Use the newest code in the API window. Codes last 10 minutes and lock after 5 wrong tries. |
| No open times | Dr Patel works weekdays 08:00 to 17:00. Dr Dlamini works weekday mornings and Saturday 08:00 to 12:00. |

## Installing a real build (without Expo Go)

For testers who shouldn't need Expo Go, or for app store submission, use Expo's build service:
```powershell
npm install -g eas-cli
cd mobile
eas login
eas build --profile preview --platform android   # gives an installable .apk link
eas build --profile preview --platform ios        # needs an Apple Developer account
```
For a build that talks to your hosted API, set `EXPO_PUBLIC_API_URL` to its `https://` address
first. App store steps are in [LAUNCH.md](LAUNCH.md).

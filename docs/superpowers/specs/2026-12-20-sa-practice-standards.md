# MediFlow against South African practice standards (December 2026)

How MediFlow measures up to the rules and market norms a South African private practice works
under, what this round changed, and what is still to do. Design work used the
[UI UX Pro Max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) skill; the review and
build followed [Superpowers](https://github.com/obra/superpowers) (brainstorm, spec, plan, tests
first, verify before done).

## 1. What the rules require, and where MediFlow stands

| Rule | What it requires | Before | Now |
|---|---|---|---|
| **Medicines Act, reg 33(3)** (prescriptions) | Prescriber name, qualification, council registration number, address; patient name, ID number, address, age and sex; date; medicine, form, strength, quantity; number of repeats | Prescriber's qualification, registration number and address missing; patient address, age and sex missing | All printed. Anything not captured is highlighted on screen before printing |
| **HPCSA ethical rule 16** (medical certificates) | Practitioner name, address, qualifications, HPCSA number; patient name; date **and time** examined; whether from own examination; lay description of illness **only with consent**; totally unfit or fit for lighter duty; exact period; issue date; initials and surname in block letters | Time, basis, fitness level, consent to show illness, qualification, HPCSA number and block-letter name missing | All printed. Doctor picks "totally unfit" or "lighter duties" and ticks consent to show the illness |
| **Medical Schemes Act, reg 5** (accounts) | Member and patient names, scheme, member number, practice number, provider registration number, ICD-10 and item codes, date of each service, cost, medicine name/quantity/dosage | ICD-10, tariff codes, practice number and scheme details already captured; provider registration number missing | Treating doctor's HPCSA number now stored. NAPPI codes for medicines are still to do |
| **Medical Schemes Act, reg 6** (late claims) | A scheme may refuse an account sent later than the end of the fourth month after the date of service | No warning | Billing shows the date of service and "Claim by" date; amber within 30 days, red once passed |
| **HPCSA Booklet 9** (records) | Keep records at least 6 years after dormant; minors until 21; mentally incompetent patients for life; no information removed, corrections dated with reason | Versioned consultations, amendment reason required, scans never deleted: already compliant | No change needed. A retention/archiving job is still to do before records age out |
| **POPIA** (health information is special personal information) | Lawful basis and consent, confidentiality undertakings, security safeguards; report **every** security compromise to the Information Regulator through its eServices portal and tell affected patients | Consent captured at registration, role-based access, audit log | No change. Breach-response steps belong in the launch plan (see 3) |
| **POPIA health regulations (6 March 2026)** | Apply to medical schemes, administrators, insurers and employers handling sick notes. Health information may only leave SA under section 72 | The medical aid card reader sends card photos to Anthropic (outside SA) | Already disclosed in the README; keep `CARD_READER=off` an option and name it in the privacy notice |
| **VAT** | Compulsory registration above R2.3 million turnover from 1 April 2026 | No VAT number field | Practice VAT number can be captured and is shown in practice details |

## 2. What SA practice systems are expected to do (market norm)

GoodX, Healthbridge, CGM MedEDI and similar products all offer:

- **Real-time claims through a switch** (Healthbridge, MediKredit/Altron SwitchOn, MediSwitch), with
  instant responses.
- **Member status validation** before the visit (is the member active, is the dependant covered).
- **Electronic remittance advice (eRA)** that reconciles payments automatically.
- **Benefit checks / quotes** before treatment.
- Claim reversals and tracking of the scheme's response.
- SMS and WhatsApp reminders, cloud access, and debtor reports by age.

MediFlow has the reminders, cloud design and age analysis. The first four need a contract with a
switching house (already listed in `docs/LAUNCH.md` section 6). Until then, claim status is tracked
by hand, and now with the four-month deadline.

## 3. Still to do (in priority order)

1. **Claims switch integration**: real-time claims, member validation, eRA reconciliation. Biggest
   gap against competitors.
2. **NAPPI codes** on medicines and consumables, so dispensing and script lines can be claimed (reg 5(h)).
3. **Practice address on the patient-facing documents** in the patient portal and phone app (sick notes
   shared with employers).
4. **Security compromise procedure** in `docs/LAUNCH.md`: who reports to the Information Regulator's
   eServices portal, and the patient notice template.
5. **Records retention job**: flag records past 6 years dormant (21st birthday for minors) for review,
   never auto-delete.
6. **Schedule 5/6 prescriptions**: quantity in words and figures for Schedule 6, and the 30-day limit.

## 4. Design system

Generated with UI UX Pro Max for "healthcare clinic practice management dashboard"
(`design-system/mediflow-practice/MASTER.md`): app-shell pattern, Minimalism & Swiss style,
Atkinson Hyperlegible, calm teal. The tool's suggested `#0891B2` teal fails WCAG contrast with
white text (3.7:1), so the applied palette darkens it:

| Token | Value | Contrast |
|---|---|---|
| `--primary` | `#0E7490` | 5.4:1 on white |
| `--primary-dark` | `#155E75` | 7.3:1 on white |
| `--ink` | `#12333F` | 12.4:1 on page background |
| `--muted` | `#4A5D66` | 6.4:1 on page background |
| `--sidebar-bg` / text | `#0F2A33` / `#B9C9D0` | 8.8:1 |

Status colours (amber waiting, blue with clinician, green seen, red alert) are unchanged. Also
applied from the tool's checklist: SVG icons in the sidebar (no emoji), visible focus rings,
44px touch targets in the nav, `prefers-reduced-motion`, keyboard-operable invoice rows, tabular
numbers for money.

## Sources

- [Medical Schemes Act regulation 5](https://www.acts.co.za/medical-/r1262_5__accounts_by_suppliers_of_services.php), [regulation 6](https://www.acts.co.za/medical/r1262_6__manner_of_payment_of_benefits)
- [Medicines Act regulation 33](https://www.acts.co.za/medicines-/n859_33__particulars_which_mus)
- [HPCSA guidance on medical certificates](https://www.hpcsa-blogs.co.za/hpcsa-guidance-on-medical-certificates/)
- [HPCSA Booklet 9, patient records](https://www.hpcsa-blogs.co.za/wp-content/uploads/2022/08/Booklet-9-Guidelines-on-Patient-Records.pdf)
- [POPIA health information regulations, 2026](https://www.eversheds-sutherland.com/en/united-states/insights/new-popia-regulations-processing-of-health-information)
- [POPIA security compromise fact sheet, 2025](https://www.acts.co.za/popia-fact-sheet-handling-security-compromises-2025/)
- [SARS VAT registration threshold](https://www.sars.gov.za/faq/what-is-the-new-threshold-for-vat-registration/)
- [Altron SwitchOn services](https://healthtech.altron.com/switchon), [GoodX on SA billing software 2026](https://goodx.co.za/blog/medical-billing-software-south-africa-2026/)

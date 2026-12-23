import { formatDate, formatDay, formatTime, label, rands, rxLine } from "@/lib/api";
import type { ReceiptPaper, VisitDocument } from "@/lib/afterVisit";

/*
 * What a patient prints: the server sends only what belongs on each paper, e.g. a certificate
 * comes without the illness unless the patient agreed to show it. Prescriptions follow
 * regulation 33(3) of the Medicines Act, certificates follow HPCSA ethical rule 16, the same
 * as the papers staff print (app/print).
 */

export function Letterhead({ practice }: { practice: ReceiptPaper["practice"] }) {
  return (
    <div style={{ borderBottom: "2px solid var(--primary)", marginBottom: "1.5rem", paddingBottom: "0.5rem" }}>
      <h2 style={{ margin: 0 }}>{practice.name}</h2>
      {practice.address && <p style={{ margin: "0.25rem 0 0" }}>{practice.address}</p>}
      <p className="muted" style={{ margin: 0 }}>{[practice.phone && `Tel ${practice.phone}`, practice.email].filter(Boolean).join(" · ")}
        {practice.bhf_practice_number && <><br />Practice no. {practice.bhf_practice_number}</>}
        {practice.vat_number && <><br />VAT no. {practice.vat_number}</>}</p>
    </div>
  );
}

/** "Dr Thandi Dlamini" -> "T. DLAMINI": rule 16 asks for initials and surname in block letters. */
function blockName(full: string) {
  const parts = full.replace(/^(dr|sr|prof|mr|mrs|ms)\.?\s+/i, "").trim().split(/\s+/);
  const surname = parts.pop() ?? full;
  return [...parts.map((x) => `${x[0]}.`), surname].join(" ").toUpperCase();
}

function Signature({ d }: { d: VisitDocument }) {
  return (
    <div style={{ marginTop: "3rem" }}>
      <p style={{ margin: 0 }}>______________________________</p>
      <p style={{ margin: "0.25rem 0 0" }}><strong>{blockName(d.doctor_name)}</strong>
        {d.doctor_qualification && <><br />{d.doctor_qualification}</>}
        {d.doctor_hpcsa_number && <><br />HPCSA reg. no. {d.doctor_hpcsa_number}</>}
        <br />Date issued: {formatDate(d.issued_on)}</p>
    </div>
  );
}

function ageOn(born: string, day: string) {
  const [y, m, d] = born.split("-").map(Number), [y2, m2, d2] = day.slice(0, 10).split("-").map(Number);
  return y2 - y - (m2 < m || (m2 === m && d2 < d) ? 1 : 0);
}

function Prescription({ d }: { d: VisitDocument }) {
  const p = d.patient, rx = d.prescription!;
  return (
    <>
      <h1>Prescription{rx.is_copy && " (copy)"}</h1>
      <dl className="doc-meta">
        <dt>Patient</dt><dd>{p.first_name} {p.last_name}</dd>
        {p.id_number && <><dt>ID number</dt><dd>{p.id_number}</dd></>}
        <dt>Age and sex</dt><dd>{ageOn(p.date_of_birth, d.issued_on)} years{p.sex && `, ${p.sex}`}</dd>
        {p.address && <><dt>Address</dt><dd>{p.address}</dd></>}
        <dt>Date</dt><dd>{formatDate(d.issued_on)}</dd>
        {rx.allergies.length > 0 && <><dt>Allergies</dt><dd><strong>{rx.allergies.join(", ")}</strong></dd></>}
      </dl>
      <ol>
        {rx.lines.map((r, i) => {
          const how = rxLine({ ...r, medicine: "" });
          return (
            <li key={i} style={{ marginBottom: "0.5rem" }}><strong>{r.medicine}</strong>{how && `, ${how}`}.
              {` Quantity: ${r.quantity || "as directed"}. Repeats: ${r.repeats ?? 0}.`}{r.instructions && ` ${r.instructions}.`}</li>
          );
        })}
      </ol>
      <Signature d={d} />
      {rx.is_copy && <p className="muted">Printed by the patient. Most pharmacies need the signed original, which the practice can give you.</p>}
    </>
  );
}

function Certificate({ d }: { d: VisitDocument }) {
  const p = d.patient, x = d.certificate!;
  return (
    <>
      <h1>Medical certificate</h1>
      <p>I, <strong>{d.doctor_name}</strong>, certify that I personally examined <strong>{p.first_name} {p.last_name}</strong>
        {p.id_number && ` (ID ${p.id_number})`} on {formatDate(x.examined_at)} at {formatTime(x.examined_at)}.</p>
      <p>Based on that examination, in my opinion they are{" "}
        <strong>{x.fitness === "light_duty" ? "fit for lighter duties only" : "totally unfit for work"}</strong> for{" "}
        <strong>{x.days} day{x.days > 1 && "s"}</strong>, {x.days > 1
          ? <>from {formatDay(x.first_day)} to {formatDay(x.last_day)}, both days included.</> : <>on {formatDay(x.first_day)}.</>}</p>
      {x.illness
        ? <p><strong>Nature of illness</strong> (shown with the patient&apos;s consent): {x.illness}</p>
        : <p className="muted">The nature of the illness is not shown, to protect the patient&apos;s privacy.</p>}
      <Signature d={d} />
    </>
  );
}

function InvoicePaper({ d }: { d: VisitDocument }) {
  const i = d.invoice!, p = d.patient, name = `${p.first_name} ${p.last_name}`;
  const sums: [string, number][] = [["Total", i.total_cents], ["Paid", i.paid_cents],
    ["To be sent to your medical aid", i.to_send_cents], ["With your medical aid", i.with_medical_aid_cents]];
  return (
    <>
      <h1>Invoice</h1>
      <dl className="doc-meta">
        <dt>Number</dt><dd>{i.number}</dd>
        <dt>Visit</dt><dd>{formatDay(i.service_date)}, {d.doctor_name}</dd>
        <dt>Patient</dt><dd>{name}</dd>
        {i.account_holder_name !== name && <><dt>Account of</dt><dd>{i.account_holder_name}</dd></>}
        {i.medical_aid && <><dt>Medical aid</dt><dd>{i.medical_aid}</dd></>}
        {i.icd10_codes.length > 0 && <><dt>ICD-10</dt><dd>{i.icd10_codes.join(", ")}</dd></>}
      </dl>
      <table><thead><tr><th>Code</th><th>What for</th><th className="num">Number</th><th className="num">Amount</th></tr></thead><tbody>
        {i.lines.map((l, n) => (
          <tr key={n}><td>{l.code}</td><td>{l.description}</td><td className="num">{l.quantity}</td><td className="num">{rands(l.quantity * l.unit_cents)}</td></tr>
        ))}
      </tbody></table>
      <ul className="plain costs" style={{ listStyle: "none", padding: 0, marginLeft: "auto", maxWidth: 360 }}>
        {sums.filter(([k, v]) => v > 0 || k === "Total").map(([k, v]) => <li key={k}><span>{k}</span><span>{rands(v)}</span></li>)}
        <li><strong>To pay now</strong><strong>{rands(i.owed_cents)}</strong></li>
      </ul>
    </>
  );
}

export function VisitPaperView({ d }: { d: VisitDocument }) {
  return (
    <article className="printable">
      <Letterhead practice={d.practice} />
      {d.prescription && <Prescription d={d} />}
      {d.certificate && <Certificate d={d} />}
      {d.invoice && <InvoicePaper d={d} />}
    </article>
  );
}

/** Proof of payment. It never says why the patient came. */
export function ReceiptView({ r }: { r: ReceiptPaper }) {
  const credit = r.method === "credit_note";
  return (
    <article className="printable">
      <Letterhead practice={r.practice} />
      <h1>{credit ? "Credit note" : "Receipt"}</h1>
      <dl className="doc-meta">
        <dt>Number</dt><dd>{r.number}</dd>
        <dt>Date</dt><dd>{formatDate(r.received_at)}</dd>
        <dt>Patient</dt><dd>{r.patient_name}</dd>
        {r.account_holder_name !== r.patient_name && <><dt>Account of</dt><dd>{r.account_holder_name}</dd></>}
        <dt>Invoice</dt><dd>{r.invoice_number} for the visit on {formatDay(r.service_date)}, {rands(r.invoice_total_cents)}</dd>
        <dt>{credit ? "Reason" : "Paid by"}</dt><dd>{credit ? r.reference : `${label(r.method)}${r.reference ? `, reference ${r.reference}` : ""}`}</dd>
        {r.received_by_name && <><dt>{credit ? "Recorded by" : "Received by"}</dt><dd>{r.received_by_name}</dd></>}
      </dl>
      <p style={{ fontSize: "1.5rem", borderTop: "1px solid var(--line)", paddingTop: "1rem" }}>{credit ? "Amount credited" : "Amount received"}: <strong>{rands(r.amount_cents)}</strong></p>
    </article>
  );
}

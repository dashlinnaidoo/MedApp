"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import Choice from "./Choice";
import { prepare } from "./Documents";
import ExpectedTests, { MatchOffer } from "./ExpectedTests";
import {
  FLAG_TEXT, api, apiBlob, formatDate, rangeText,
  type Analyte, type LabValue, type Patient, type Result, type ResultsCatalogue, type Role,
} from "@/lib/api";

/*
 * Blood results and radiology results on the staff patient page (doctors and nurses).
 *
 * Capture: pick the panel (FBC, U&E, lipogram...) and type only the numbers.
 * Units and reference ranges fill in from the catalogue, and each value is
 * flagged high, low or critical. Radiology: pick the type of scan and the part
 * of the body, then paste the impression and report.
 *
 * A doctor reviews each result and can release it to the patient with a
 * plain-language message. Patients never see a result before that.
 */

const today = () => new Date().toISOString().slice(0, 10);

function defaultRange(a: Analyte, sex: string | null): [number | null, number | null] {
  if (sex === "female" && (a.low_f != null || a.high_f != null)) return [a.low_f, a.high_f];
  if (sex === "male" && (a.low_m != null || a.high_m != null)) return [a.low_m, a.high_m];
  if (a.low != null || a.high != null) return [a.low, a.high];
  const lows = [a.low_f, a.low_m].filter((x): x is number => x != null);
  const highs = [a.high_f, a.high_m].filter((x): x is number => x != null);
  return [lows.length ? Math.min(...lows) : null, highs.length ? Math.max(...highs) : null];
}

function FlagCell({ v }: { v: Pick<LabValue, "value" | "flag" | "unit"> }) {
  return (
    <td className={v.flag ? "flag-bad" : ""}>
      <strong>{v.value}</strong> {v.unit}
      {v.flag && <span className={`flag f-${v.flag}`} title={FLAG_TEXT[v.flag]}>{v.flag}</span>}
    </td>
  );
}

export default function Results({ patient, role }: { patient: Patient; role: Role }) {
  const [tab, setTab] = useState<"lab" | "radiology">("lab");
  const [cat, setCat] = useState<ResultsCatalogue | null>(null);
  const [results, setResults] = useState<Result[] | null>(null);
  const [adding, setAdding] = useState(false);
  const [added, setAdded] = useState<Result | null>(null);
  const [trend, setTrend] = useState<string | null>(null);
  const [error, setError] = useState("");
  const isDoctor = role === "doctor" || role === "system_admin";

  const load = useCallback(() => {
    api<Result[]>(`/patients/${patient.id}/results`).then(setResults).catch((e) => setError(e.message));
  }, [patient.id]);
  useEffect(() => {
    load();
    api<ResultsCatalogue>("/results/catalogue").then(setCat).catch(() => {});
  }, [load]);
  // Opened from the results inbox or a "Results" button (…#results): bring this section into view.
  useEffect(() => {
    if (results && window.location.hash === "#results") document.getElementById("results")?.scrollIntoView({ block: "start" });
  }, [results]);

  const shown = (results ?? []).filter((r) => r.kind === tab);
  const unreviewed = (results ?? []).filter((r) => !r.reviewed_at).length;

  return (
    <section className="card" id="results">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <h2>Results{unreviewed > 0 && <span className="pill s-pending" style={{ marginLeft: 8 }}>{unreviewed} to review</span>}</h2>
        <span className="row" style={{ flex: "0 0 auto" }}>
          <span className="chips" role="tablist">
            <button role="tab" aria-pressed={tab === "lab"} onClick={() => { setTab("lab"); setAdding(false); }}>Blood results</button>
            <button role="tab" aria-pressed={tab === "radiology"} onClick={() => { setTab("radiology"); setAdding(false); }}>Radiology</button>
          </span>
          {!adding && <button className="small" style={{ flex: "0 0 auto" }} onClick={() => setAdding(true)}>
            {tab === "lab" ? "Add blood result" : "Add radiology report"}</button>}
        </span>
      </div>
      {error && <p className="error">{error}</p>}
      {adding && cat && (
        <ResultForm kind={tab} cat={cat} patient={patient}
          onDone={(saved) => { setAdding(false); setAdded(saved); if (saved) load(); }} />
      )}
      {added && <MatchOffer key={added.id} result={added} onDone={() => { setAdded(null); load(); }} />}
      <ExpectedTests patientId={patient.id} results={results ?? undefined} onMatched={() => setAdded(null)} />
      {results && shown.length === 0 && !adding && (
        <p className="muted">{tab === "lab" ? "No blood results yet." : "No radiology reports yet."}</p>
      )}
      {trend && results && <Trend code={trend} results={results} onClose={() => setTrend(null)} />}
      {shown.map((r) => (
        <ResultCard key={r.id} r={r} cat={cat} isDoctor={isDoctor} onChange={load} onTrend={setTrend}
          hasHistory={(code) => (results ?? []).filter((x) => x.values.some((v) => v.code === code)).length > 1} />
      ))}
    </section>
  );
}

function ResultCard({ r, cat, isDoctor, onChange, onTrend, hasHistory }: {
  r: Result; cat: ResultsCatalogue | null; isDoctor: boolean; onChange: () => void;
  onTrend: (code: string) => void; hasHistory: (code: string) => boolean;
}) {
  const [mode, setMode] = useState<"" | "release" | "remove">("");
  const [flag, setFlag] = useState(r.patient_flag ?? (r.finding === "normal" ? "normal" : "see_doctor"));
  const [note, setNote] = useState(r.patient_note);
  const [reason, setReason] = useState("");
  const [showReport, setShowReport] = useState(false);
  const [error, setError] = useState("");

  async function act(path: string, body?: unknown) {
    setError("");
    try {
      await api(path, { method: "POST", body: body ? JSON.stringify(body) : undefined });
      setMode(""); onChange();
    } catch (e) { setError((e as Error).message); }
  }
  async function openFile() {
    try {
      const b = await apiBlob(`/documents/${r.document_id}/file`);
      window.open(URL.createObjectURL(b), "_blank", "noopener");
    } catch (e) { setError((e as Error).message); }
  }

  return (
    <div className={`result f-${r.finding}`}>
      <div className="row" style={{ alignItems: "baseline" }}>
        <div style={{ flex: "1 1 auto" }}>
          <strong>{r.title}</strong> <span className="muted">{formatDate(r.taken_on)}
            {r.provider ? `, ${r.provider}` : ""}{r.reference ? ` (ref ${r.reference})` : ""}</span>
        </div>
        <span className="row" style={{ flex: "0 0 auto", gap: "0.4rem" }}>
          <span className={`pill s-${r.finding === "normal" ? "completed" : r.finding === "urgent" ? "rejected" : "pending"}`}>
            {r.finding === "normal" ? "Normal" : r.finding === "urgent" ? "Urgent" : "Abnormal"}</span>
          {r.reviewed_at ? <span className="pill">Reviewed{r.reviewed_by_name ? ` by ${r.reviewed_by_name}` : ""}</span>
            : <span className="pill s-pending">Not reviewed</span>}
          {r.released_at && <span className="pill s-approved">Shared with patient</span>}
        </span>
      </div>

      {r.kind === "lab" ? (
        <table className="lab"><thead><tr><th>Test</th><th>Result</th><th>Normal range</th></tr></thead><tbody>
          {r.values.map((v, i) => (
            <tr key={i}>
              <td>{v.code && hasHistory(v.code)
                ? <a href="#" onClick={(e) => { e.preventDefault(); onTrend(v.code); }} title="Show trend">{v.name} ↗</a>
                : v.name}</td>
              <FlagCell v={v} />
              <td className="muted">{rangeText(v.low, v.high)}</td>
            </tr>
          ))}
        </tbody></table>
      ) : (
        <>
          {r.impression && <p><strong>Impression:</strong> {r.impression}</p>}
          {r.radiologist && <p className="muted">Reported by {r.radiologist}</p>}
          {r.report && (showReport
            ? <p style={{ whiteSpace: "pre-wrap" }}>{r.report}</p>
            : <a href="#" onClick={(e) => { e.preventDefault(); setShowReport(true); }}>Show full report</a>)}
        </>
      )}
      {r.comment && <p className="muted"><strong>Clinical note:</strong> {r.comment}</p>}
      {r.released_at && <p className="muted">Patient sees: “{cat?.patient_flags.find((f) => f.value === r.patient_flag)?.label}”
        {r.patient_note ? ` and “${r.patient_note}”` : ""}</p>}
      {error && <p className="error">{error}</p>}

      {mode === "" && (
        <p className="row" style={{ gap: "0.5rem", marginBottom: 0 }}>
          {r.document_id && <button className="secondary small" style={{ flex: "0 0 auto" }} onClick={openFile}>Open report</button>}
          {isDoctor && !r.reviewed_at && <button className="small" style={{ flex: "0 0 auto" }}
            onClick={() => act(`/results/${r.id}/review`)}>Mark reviewed</button>}
          {isDoctor && <button className="secondary small" style={{ flex: "0 0 auto" }} onClick={() => setMode("release")}>
            {r.released_at ? "Change patient message" : "Share with patient"}</button>}
          <a href="#" className="muted" style={{ flex: "0 0 auto" }} onClick={(e) => { e.preventDefault(); setMode("remove"); }}>Remove</a>
        </p>
      )}
      {mode === "release" && cat && (
        <form className="scan-box" onSubmit={(e) => { e.preventDefault(); act(`/results/${r.id}/release`, { patient_flag: flag, patient_note: note }); }}>
          <label>What should the patient be told?</label>
          <select value={flag} onChange={(e) => setFlag(e.target.value)}>
            {cat.patient_flags.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
          </select>
          <label>Message in plain words (optional)</label>
          <textarea value={note} onChange={(e) => setNote(e.target.value)}
            placeholder="e.g. Your iron is a little low. Please start the tablets and we will recheck in 3 months." />
          <p className="muted">The patient gets a message that results are ready, never the results themselves.</p>
          <span className="row" style={{ gap: "0.5rem" }}>
            <button type="submit" className="small" style={{ flex: "0 0 auto" }}>{r.released_at ? "Save" : "Share"}</button>
            <button type="button" className="secondary small" style={{ flex: "0 0 auto" }} onClick={() => setMode("")}>Cancel</button>
          </span>
        </form>
      )}
      {mode === "remove" && (
        <form className="scan-box" onSubmit={(e) => { e.preventDefault(); act(`/results/${r.id}/remove`, { reason }); }}>
          <label>Why remove it?</label>
          <Choice ariaLabel="Why remove it?" value={reason} onChange={setReason} required
            options={["Captured on the wrong patient", "Duplicate", "Typing error, captured again"]} />
          <span className="row" style={{ gap: "0.5rem", marginTop: "0.5rem" }}>
            <button type="submit" className="danger small" style={{ flex: "0 0 auto" }} disabled={reason.length < 3}>Remove</button>
            <button type="button" className="secondary small" style={{ flex: "0 0 auto" }} onClick={() => setMode("")}>Keep</button>
          </span>
        </form>
      )}
    </div>
  );
}

/** One test over time, with the normal range shaded. */
function Trend({ code, results, onClose }: { code: string; results: Result[]; onClose: () => void }) {
  const points = useMemo(() => results
    .flatMap((r) => r.values.filter((v) => v.code === code).map((v) => ({ day: r.taken_on, ...v })))
    .sort((a, b) => a.day.localeCompare(b.day)), [code, results]);
  if (points.length === 0) return null;
  const last = points[points.length - 1];
  const W = 520, H = 160, P = 28;
  const vals = points.map((p) => p.value).concat([last.low, last.high].filter((x): x is number => x != null));
  const min = Math.min(...vals), max = Math.max(...vals);
  const pad = (max - min || 1) * 0.15;
  const lo = min - pad, hi = max + pad;
  const x = (i: number) => P + (points.length === 1 ? (W - 2 * P) / 2 : (i * (W - 2 * P)) / (points.length - 1));
  const y = (v: number) => H - P - ((v - lo) / (hi - lo)) * (H - 2 * P);
  const bandTop = y(last.high ?? hi), bandBottom = y(last.low ?? lo);
  return (
    <div className="scan-box">
      <div className="row"><strong style={{ flex: "1 1 auto" }}>{last.name} over time ({last.unit})</strong>
        <button className="secondary small" style={{ flex: "0 0 auto" }} onClick={onClose}>Close</button></div>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${last.name} trend`} style={{ width: "100%", maxWidth: W }}>
        <rect x={P} y={bandTop} width={W - 2 * P} height={Math.max(0, bandBottom - bandTop)} fill="var(--done-tint)" />
        <polyline fill="none" stroke="var(--primary)" strokeWidth="2"
          points={points.map((p, i) => `${x(i)},${y(p.value)}`).join(" ")} />
        {points.map((p, i) => (
          <g key={i}>
            <circle cx={x(i)} cy={y(p.value)} r="4" fill={p.flag ? "var(--alert)" : "var(--primary)"} />
            <text x={x(i)} y={y(p.value) - 8} textAnchor="middle" fontSize="11">{p.value}</text>
            <text x={x(i)} y={H - 8} textAnchor="middle" fontSize="10" fill="var(--muted)">{p.day.slice(2)}</text>
          </g>
        ))}
      </svg>
      <p className="muted" style={{ margin: 0 }}>Green band: normal range {rangeText(last.low, last.high)}</p>
    </div>
  );
}

type Row = { code: string; name: string; unit: string; value: string; low: string; high: string };

function ResultForm({ kind, cat, patient, onDone }: {
  kind: "lab" | "radiology"; cat: ResultsCatalogue; patient: Patient; onDone: (saved: Result | null) => void;
}) {
  const [f, setF] = useState<Record<string, string>>({ taken_on: today(), laterality: "Not applicable", finding: "normal" });
  const [rows, setRows] = useState<Row[]>([]);
  const [file, setFile] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const put = (k: string, v: string) => setF((x) => ({ ...x, [k]: v }));

  function pickPanel(name: string) {
    put("panel", name);
    const panel = cat.lab_panels.find((p) => p.name === name);
    const fromPanel = (panel?.analytes ?? []).map((a) => {
      const [lo, hi] = defaultRange(a, patient.sex);
      return { code: a.code, name: a.name, unit: a.unit, value: "", low: lo == null ? "" : String(lo), high: hi == null ? "" : String(hi) };
    });
    setRows(fromPanel.length ? fromPanel : [{ code: "", name: "", unit: "", value: "", low: "", high: "" }]);
  }
  const setRow = (i: number, k: keyof Row, v: string) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const num = (s: string) => (s.trim() === "" ? null : Number(s));

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    const values = rows.filter((r) => r.value.trim() !== "").map((r) => ({
      code: r.code, name: r.name, unit: r.unit, value: Number(r.value), low: num(r.low), high: num(r.high),
    }));
    try {
      onDone(await api<Result>(`/patients/${patient.id}/results`, { method: "POST", body: JSON.stringify({
        kind, ...f, values, data_base64: file, finding: kind === "radiology" ? f.finding : null,
      }) }));
    } catch (err) { setError((err as Error).message); setBusy(false); }
  }

  return (
    <form className="scan-box" onSubmit={save}>
      <div className="row">
        <div><label>{kind === "lab" ? "Date blood was taken" : "Date of scan"}</label>
          <input type="date" required max={today()} value={f.taken_on} onChange={(e) => put("taken_on", e.target.value)} /></div>
        <div><label>{kind === "lab" ? "Laboratory" : "Radiology practice"}</label>
          {kind === "lab"
            ? <Choice ariaLabel="Laboratory" value={f.provider ?? ""} onChange={(v) => put("provider", v)} options={cat.labs.filter((l) => l !== "Other")} />
            : <input value={f.provider ?? ""} onChange={(e) => put("provider", e.target.value)} placeholder="e.g. Morton & Partners" />}</div>
        <div><label>Reference number</label><input value={f.reference ?? ""} onChange={(e) => put("reference", e.target.value)} /></div>
      </div>

      {kind === "lab" ? (
        <>
          <label>Test or panel</label>
          <select required value={f.panel ?? ""} onChange={(e) => pickPanel(e.target.value)}>
            <option value="">Choose…</option>
            {cat.lab_panels.map((p) => <option key={p.name} value={p.name}>{p.name}</option>)}
          </select>
          {rows.length > 0 && (
            <table className="lab" style={{ marginTop: "0.75rem" }}>
              <thead><tr><th>Test</th><th>Result</th><th>Unit</th><th>Low</th><th>High</th></tr></thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i}>
                    <td>{r.code ? r.name : <input aria-label="Test name" required value={r.name} placeholder="Test name"
                      onChange={(e) => setRow(i, "name", e.target.value)} />}</td>
                    <td><input aria-label={`${r.name} result`} inputMode="decimal" value={r.value} style={{ maxWidth: 110 }}
                      onChange={(e) => setRow(i, "value", e.target.value.replace(",", "."))} /></td>
                    <td>{r.code ? <span className="muted">{r.unit}</span>
                      : <input aria-label="Unit" value={r.unit} style={{ maxWidth: 90 }} onChange={(e) => setRow(i, "unit", e.target.value)} />}</td>
                    <td><input aria-label="Low" inputMode="decimal" value={r.low} style={{ maxWidth: 80 }} onChange={(e) => setRow(i, "low", e.target.value)} /></td>
                    <td><input aria-label="High" inputMode="decimal" value={r.high} style={{ maxWidth: 80 }} onChange={(e) => setRow(i, "high", e.target.value)} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {rows.length > 0 && (
            <p className="muted" style={{ marginBottom: 0 }}>
              Leave a test blank if it wasn&apos;t done. Ranges are typical adult ranges{patient.sex ? ` for a ${patient.sex} patient` : ""}:
              change them to match the lab report.{" "}
              <a href="#" onClick={(e) => { e.preventDefault(); setRows([...rows, { code: "", name: "", unit: "", value: "", low: "", high: "" }]); }}>
                Add another test</a>
            </p>
          )}
        </>
      ) : (
        <>
          <div className="row">
            <div><label>Type of scan</label>
              <select required value={f.modality ?? ""} onChange={(e) => put("modality", e.target.value)}>
                <option value="">Choose…</option>{cat.modalities.map((m) => <option key={m}>{m}</option>)}
              </select></div>
            <div><label>Part of the body</label>
              <select required value={f.body_region ?? ""} onChange={(e) => put("body_region", e.target.value)}>
                <option value="">Choose…</option>{cat.body_regions.map((m) => <option key={m}>{m}</option>)}
              </select></div>
            <div><label>Side</label>
              <select value={f.laterality} onChange={(e) => put("laterality", e.target.value)}>
                {cat.laterality.map((m) => <option key={m}>{m}</option>)}
              </select></div>
          </div>
          <div className="row">
            <div><label>Radiologist</label><input value={f.radiologist ?? ""} onChange={(e) => put("radiologist", e.target.value)} /></div>
            <div><label>Finding</label>
              <select value={f.finding} onChange={(e) => put("finding", e.target.value)}>
                {cat.findings.map((x) => <option key={x.value} value={x.value}>{x.label}</option>)}
              </select></div>
          </div>
          <label>Impression / conclusion</label>
          <textarea required value={f.impression ?? ""} onChange={(e) => put("impression", e.target.value)} style={{ minHeight: 60 }} />
          <label>Full report (optional)</label>
          <textarea value={f.report ?? ""} onChange={(e) => put("report", e.target.value)} />
        </>
      )}

      <label>Clinical note (staff only)</label>
      <input value={f.comment ?? ""} onChange={(e) => put("comment", e.target.value)} placeholder="e.g. Repeat in 3 months" />
      <label>Scan or PDF of the report (optional)</label>
      <input type="file" accept="image/*,application/pdf"
        onChange={async (e) => { const fl = e.target.files?.[0]; setFile(fl ? await prepare(fl) : null); }} />
      {error && <p className="error">{error}</p>}
      <p className="row" style={{ gap: "0.5rem" }}>
        <button type="submit" style={{ flex: "0 0 auto" }} disabled={busy}>{busy ? "Saving…" : "Save result"}</button>
        <button type="button" className="secondary" style={{ flex: "0 0 auto" }} onClick={() => onDone(null)}>Cancel</button>
      </p>
    </form>
  );
}

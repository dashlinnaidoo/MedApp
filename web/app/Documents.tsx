"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, apiBlob, formatDate, type DocKind, type PatientDocument } from "@/lib/api";

/*
 * Scanned documents: medical aid cards, prescriptions and sick notes.
 * Used on the staff patient page and in the patient web portal.
 *
 * "Use camera" opens the camera on a tablet or phone. "Choose file" takes a
 * photo or a PDF from a desktop scanner. Large photos are shrunk in the
 * browser before upload so they stay quick to send and to open.
 */

export const KIND: Record<ScanKind, { label: string; plural: string; hint: string }> = {
  medical_aid_card: { label: "Medical aid card", plural: "Medical aid cards",
    hint: "Scan the front and the back. Lay the card flat on a dark surface." },
  prescription: { label: "Prescription", plural: "Prescriptions",
    hint: "For example a script from a specialist or another doctor." },
  sick_note: { label: "Sick note", plural: "Sick notes",
    hint: "Keep a copy so the patient or their employer can have one at any time." },
};
// Lab and radiology reports live with their results, not in this list.
type ScanKind = Exclude<DocKind, "lab_report" | "radiology_report">;
const KINDS = Object.keys(KIND) as ScanKind[];
const MAX_SIDE = 2000;

function readAsDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result as string);
    r.onerror = () => reject(new Error("The file could not be read"));
    r.readAsDataURL(blob);
  });
}

/** Shrinks big photos to at most 2000px on the long side, as JPEG. PDFs pass through. */
export async function prepare(file: File): Promise<string> {
  if (!file.type.startsWith("image/") || file.type === "image/png" && file.size < 1_500_000) return readAsDataUrl(file);
  const bitmap = await createImageBitmap(file).catch(() => null);
  if (!bitmap) return readAsDataUrl(file);
  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", 0.82);
}

function describe(d: PatientDocument) {
  if (d.kind === "sick_note" && d.covers_from) {
    return d.covers_to && d.covers_to !== d.covers_from
      ? `Off work ${formatDate(d.covers_from)} to ${formatDate(d.covers_to)}`
      : `Off work ${formatDate(d.covers_from)}`;
  }
  return d.title || (d.issued_on ? `Dated ${formatDate(d.issued_on)}` : "");
}

export type DocumentPaths = {
  list: string;
  upload: string;
  file: (id: string) => string;
  remove: (id: string) => string;
};

// Medical aid cards are scanned from the details form, where the card fills in the fields.
const SCAN_HERE: ScanKind[] = ["prescription", "sick_note"];

export default function Documents({ paths, token, people, canScan = true, staff = false, title = "Scanned documents",
  uploadExtra, emptyText }: {
  paths: DocumentPaths;
  /** Sent with every upload, e.g. the consultation a doctor scans the script in. */
  uploadExtra?: Record<string, string>;
  emptyText?: string;
  token?: string | null;
  /** In the portal: the patient and their dependants, so a parent can scan for a child. */
  people?: { id: string; first_name: string }[];
  canScan?: boolean;
  /** Staff must give a reason to remove a document; patients can only remove their own photos. */
  staff?: boolean;
  title?: string;
}) {
  const [docs, setDocs] = useState<PatientDocument[] | null>(null);
  const [scanKind, setScanKind] = useState<ScanKind | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    api<PatientDocument[]>(paths.list, {}, token ?? undefined)
      .then((all) => setDocs(all.filter((d) => (KINDS as DocKind[]).includes(d.kind)))).catch((e) => setError(e.message));
  }, [paths.list, token]);
  useEffect(() => { load(); }, [load]);

  const nameOf = (id: string) => (people && people.length > 1 ? people.find((p) => p.id === id)?.first_name : undefined);

  return (
    <section className="card">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <h2>{title}</h2>
        {canScan && !scanKind && (
          <span className="row" style={{ flex: "0 0 auto" }}>
            {SCAN_HERE.map((k) => (
              <button key={k} className="secondary small" style={{ flex: "0 0 auto" }} onClick={() => setScanKind(k)}>
                Scan {KIND[k].label.toLowerCase()}
              </button>
            ))}
          </span>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      {scanKind && (
        <ScanBox kind={scanKind} people={people} token={token} uploadPath={paths.upload} extra={uploadExtra}
          onDone={(saved) => { setScanKind(null); if (saved) load(); }} />
      )}
      {docs?.length === 0 && !scanKind && <p className="muted">{emptyText ?? "No medical aid card, prescriptions or sick notes scanned yet."}</p>}
      {KINDS.map((k) => {
        const list = (docs ?? []).filter((d) => d.kind === k);
        if (!list.length) return null;
        return (
          <div key={k}>
            <h3>{list.length > 1 ? KIND[k].plural : KIND[k].label}</h3>
            <div className="docs">
              {list.map((d) => (
                <DocTile key={d.id} doc={d} token={token} filePath={paths.file(d.id)} owner={nameOf(d.patient_id)}
                  removable={staff ? d.can_open : d.added_by_patient} needsReason={staff}
                  onRemove={async (reason) => {
                    await api(paths.remove(d.id), { method: "POST", body: staff ? JSON.stringify({ reason }) : undefined },
                      token ?? undefined);
                    load();
                  }} />
              ))}
            </div>
          </div>
        );
      })}
    </section>
  );
}

function ScanBox({ kind: initialKind, people, token, uploadPath, extra, onDone }: {
  kind: ScanKind; people?: { id: string; first_name: string }[]; token?: string | null; uploadPath: string;
  extra?: Record<string, string>;
  onDone: (saved: boolean) => void;
}) {
  const [kind, setKind] = useState<ScanKind>(initialKind);
  const [forId, setForId] = useState(people?.[0]?.id);
  const [data, setData] = useState<string | null>(null);
  const [side, setSide] = useState("Front");
  const [form, setForm] = useState({ title: "", issued_on: "", covers_from: "", covers_to: "", note: "" });
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(0);
  const [error, setError] = useState("");
  const camera = useRef<HTMLInputElement>(null);
  const picker = useRef<HTMLInputElement>(null);

  async function onFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setError("");
    try { setData(await prepare(file)); } catch (err) { setError((err as Error).message); }
  }

  async function save() {
    if (!data) return;
    setBusy(true); setError("");
    const sick = kind === "sick_note";
    try {
      await api(uploadPath, {
        method: "POST",
        body: JSON.stringify({
          ...extra, kind, data_base64: data, for_patient_id: forId, note: form.note,
          title: kind === "medical_aid_card" ? side : form.title,
          issued_on: form.issued_on || null,
          covers_from: sick && form.covers_from ? form.covers_from : null,
          covers_to: sick && (form.covers_to || form.covers_from) ? (form.covers_to || form.covers_from) : null,
        }),
      }, token ?? undefined);
      setSaved((n) => n + 1);
      setData(null);
      setForm({ title: "", issued_on: "", covers_from: "", covers_to: "", note: "" });
      if (kind === "medical_aid_card" && side === "Front") setSide("Back");
      else onDone(true);
    } catch (err) { setError((err as Error).message); }
    setBusy(false);
  }

  const isPdf = data?.startsWith("data:application/pdf");

  return (
    <div className="scan-box">
      <div className="chips">
        {SCAN_HERE.map((k) => (
          <button key={k} type="button" aria-pressed={k === kind} onClick={() => setKind(k)}>{KIND[k].label}</button>
        ))}
      </div>
      <p className="muted">{KIND[kind].hint}</p>
      {people && people.length > 1 && (
        <>
          <label>Whose is it?</label>
          <div className="chips">
            {people.map((p) => (
              <button key={p.id} type="button" aria-pressed={p.id === forId} onClick={() => setForId(p.id)}>{p.first_name}</button>
            ))}
          </div>
        </>
      )}
      {kind === "medical_aid_card" && (
        <div className="chips" style={{ marginTop: "0.5rem" }}>
          {["Front", "Back"].map((x) => (
            <button key={x} type="button" aria-pressed={side === x} onClick={() => setSide(x)}>{x}</button>
          ))}
        </div>
      )}
      {kind !== "medical_aid_card" && (
        <div className="row">
          {kind === "prescription" && (
            <div><label htmlFor="doc-title">Written by (optional)</label>
              <input id="doc-title" value={form.title} placeholder="e.g. Dr Mokoena, cardiologist"
                onChange={(e) => setForm({ ...form, title: e.target.value })} /></div>
          )}
          <div><label htmlFor="doc-issued">Date on the document</label>
            <input id="doc-issued" type="date" value={form.issued_on} onChange={(e) => setForm({ ...form, issued_on: e.target.value })} /></div>
          {kind === "sick_note" && (
            <>
              <div><label htmlFor="doc-from">First day off work</label>
                <input id="doc-from" type="date" value={form.covers_from} onChange={(e) => setForm({ ...form, covers_from: e.target.value })} /></div>
              <div><label htmlFor="doc-to">Last day off work</label>
                <input id="doc-to" type="date" value={form.covers_to} min={form.covers_from || undefined}
                  onChange={(e) => setForm({ ...form, covers_to: e.target.value })} /></div>
            </>
          )}
        </div>
      )}

      <input ref={camera} type="file" accept="image/*" capture="environment" hidden onChange={onFile} />
      <input ref={picker} type="file" accept="image/jpeg,image/png,image/webp,application/pdf" hidden onChange={onFile} />
      {data && (isPdf
        ? <p className="notice" style={{ marginTop: "0.75rem" }}>PDF ready to save.</p>
        : <img className="preview" src={data} alt="Preview of the scan" />)}
      {saved > 0 && !data && <p className="ok">Saved.{kind === "medical_aid_card" && side === "Back" ? " Now scan the back." : ""}</p>}
      {error && <p className="error">{error}</p>}
      <p className="row" style={{ marginBottom: 0 }}>
        {data ? (
          <button type="button" onClick={save} disabled={busy} style={{ flex: "0 0 auto" }}>
            {busy ? "Saving…" : `Save ${KIND[kind].label.toLowerCase()}${kind === "medical_aid_card" ? ` (${side.toLowerCase()})` : ""}`}
          </button>
        ) : null}
        <button type="button" className={data ? "secondary" : ""} style={{ flex: "0 0 auto" }} onClick={() => camera.current?.click()}>
          {data ? "Take it again" : kind === "medical_aid_card" ? `Use camera for the ${side.toLowerCase()}` : "Use camera"}
        </button>
        <button type="button" className="secondary" style={{ flex: "0 0 auto" }} onClick={() => picker.current?.click()}>
          Choose file or scan
        </button>
        <button type="button" className="secondary" style={{ flex: "0 0 auto" }} onClick={() => onDone(saved > 0)}>
          {saved > 0 ? "Done" : "Cancel"}
        </button>
      </p>
    </div>
  );
}

function DocTile({ doc, token, filePath, owner, removable, needsReason, onRemove }: {
  doc: PatientDocument; token?: string | null; filePath: string; owner?: string;
  removable: boolean; needsReason: boolean; onRemove: (reason: string) => Promise<void>;
}) {
  const [url, setUrl] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const isImage = doc.content_type.startsWith("image/");

  // Load the file once so images can show as a thumbnail. Object URLs are
  // freed when the tile goes away, so nothing lingers in the browser.
  useEffect(() => {
    if (!doc.can_open) return;
    let made: string | null = null;
    apiBlob(filePath, token ?? undefined)
      .then((b) => { made = URL.createObjectURL(b); setUrl(made); })
      .catch((e) => setError(e.message));
    return () => { if (made) URL.revokeObjectURL(made); };
  }, [doc.can_open, filePath, token]);

  const name = `${doc.kind.replaceAll("_", "-")}-${doc.issued_on ?? doc.created_at.slice(0, 10)}.${isImage ? doc.content_type.split("/")[1].replace("jpeg", "jpg") : "pdf"}`;

  return (
    <div className="doc">
      {!doc.can_open ? (
        <div className="thumb locked">Only doctors and nurses can open scanned prescriptions.</div>
      ) : (
        <button type="button" className="thumb" title="Open full size" disabled={!url}
          onClick={() => url && window.open(url, "_blank", "noopener")}>
          {url && isImage ? <img src={url} alt={`${KIND[doc.kind as ScanKind].label} ${doc.title}`} /> : isImage ? "Loading…" : "PDF"}
        </button>
      )}
      <strong>{KIND[doc.kind as ScanKind].label}{owner ? `, ${owner}` : ""}</strong>
      {describe(doc) && <span>{describe(doc)}</span>}
      <small>Added {formatDate(doc.created_at)} by {doc.uploaded_by_name || "the practice"}</small>
      {error && <small className="error">{error}</small>}
      {url && (
        <span className="row" style={{ gap: "0.4rem" }}>
          <button type="button" className="secondary small" style={{ flex: "0 0 auto" }}
            onClick={() => window.open(url, "_blank", "noopener")}>Open or print</button>
          <a href={url} download={name} style={{ flex: "0 0 auto" }}>Download</a>
        </span>
      )}
      {removable && !removing && (
        <a href="#" className="muted" onClick={(e) => { e.preventDefault(); setRemoving(true); }}>Remove</a>
      )}
      {removing && (
        <form onSubmit={async (e) => {
          e.preventDefault();
          try { await onRemove(reason); } catch (err) { setError((err as Error).message); setRemoving(false); }
        }}>
          {needsReason && (
            <input aria-label="Why remove it?" placeholder="Why? e.g. wrong patient" value={reason} required minLength={3}
              onChange={(e) => setReason(e.target.value)} />
          )}
          <span className="row" style={{ gap: "0.4rem", marginTop: "0.4rem" }}>
            <button type="submit" className="danger small" style={{ flex: "0 0 auto" }}>Remove</button>
            <button type="button" className="secondary small" style={{ flex: "0 0 auto" }} onClick={() => setRemoving(false)}>Keep</button>
          </span>
        </form>
      )}
    </div>
  );
}

export type CardDetails = {
  medical_aid_scheme: string | null; medical_aid_plan: string | null; medical_aid_number: string | null;
  dependant_code: string | null; member_name: string | null;
};

/**
 * "Scan medical aid card" on a details form. Saves the photo to the patient's
 * documents and reads the scheme, plan, member number and dependant code off
 * it. `onRead` fills the form; nothing is saved until the person presses Save.
 */
export function CardScan({ path, token, onRead }: {
  path: string; token?: string | null; onRead: (d: CardDetails) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; ok: boolean } | null>(null);
  const camera = useRef<HTMLInputElement>(null);
  const picker = useRef<HTMLInputElement>(null);

  async function onFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBusy(true); setMessage(null);
    try {
      const data = await prepare(file);
      const out = await api<{ details: CardDetails | null; message: string }>(path, {
        method: "POST", body: JSON.stringify({ data_base64: data, side: "Front" }),
      }, token ?? undefined);
      setMessage({ text: out.message, ok: !!out.details });
      if (out.details) onRead(out.details);
    } catch (err) { setMessage({ text: (err as Error).message, ok: false }); }
    setBusy(false);
  }

  return (
    <div className="scan-box" style={{ marginTop: "1rem" }}>
      <strong>Medical aid card</strong>
      <p className="muted" style={{ margin: "0.25rem 0 0.6rem" }}>Scan the front of the card and the details below fill in
        for you to check. The photo is kept with the documents.</p>
      <input ref={camera} type="file" accept="image/*" capture="environment" hidden onChange={onFile} />
      <input ref={picker} type="file" accept="image/jpeg,image/png,image/webp,application/pdf" hidden onChange={onFile} />
      <span className="row" style={{ gap: "0.5rem" }}>
        <button type="button" style={{ flex: "0 0 auto" }} disabled={busy} onClick={() => camera.current?.click()}>
          {busy ? "Reading the card…" : "Scan medical aid card"}
        </button>
        <button type="button" className="secondary" style={{ flex: "0 0 auto" }} disabled={busy}
          onClick={() => picker.current?.click()}>Choose a photo or scan</button>
      </span>
      {message && <p className={message.ok ? "notice" : "muted"} style={{ margin: "0.75rem 0 0" }}>{message.text}</p>}
    </div>
  );
}

"use client";

import { useEffect, useRef, useState } from "react";
import { ReceiptView, VisitPaperView } from "../PrintedDocuments";
import { api } from "@/lib/api";
import type { ReceiptPaper, VisitDocument } from "@/lib/afterVisit";

/** One paper for a patient to print. From the patient website it is /document?visit=…&kind=….
 *  The phone app opens /document#secret, which works once: the part after # never reaches a web server's log. */
export default function DocumentPage() {
  const [paper, setPaper] = useState<{ document: VisitDocument | null; receipt: ReceiptPaper | null } | null>(null);
  const [byLink, setByLink] = useState(false);
  const [error, setError] = useState("");
  const asked = useRef(false);
  useEffect(() => {
    if (asked.current) return; // asking twice would use the link up
    asked.current = true;
    const secret = window.location.hash.slice(1), q = new URLSearchParams(window.location.search);
    const token = sessionStorage.getItem("mediflow.patientToken");
    if (secret) {
      setByLink(true);
      window.history.replaceState(null, "", window.location.pathname);
      api<{ document: VisitDocument | null; receipt: ReceiptPaper | null }>("/portal/documents/open",
        { method: "POST", body: JSON.stringify({ token: secret }) }, null).then(setPaper).catch((e) => setError(e.message));
    } else if (!token) {
      setError("Please sign in on the patient website first, then open the document from your visit.");
    } else {
      api<VisitDocument>(`/portal/visits/${encodeURIComponent(q.get("visit") ?? "")}/documents/${encodeURIComponent(q.get("kind") ?? "")}`, {}, token)
        .then((document) => setPaper({ document, receipt: null })).catch((e) => setError(e.message));
    }
  }, []);

  return (
    <main>
      <p className="no-print buttons" style={{ justifyContent: "center" }}>
        {paper && <button onClick={() => window.print()}>Print or save</button>}
        {!byLink && <button className="secondary" onClick={() => (window.history.length > 1 ? window.history.back() : window.close())}>Back</button>}
      </p>
      {error && <p className="alert" role="alert">{error}</p>}
      {!paper && !error && <p className="muted">Loading…</p>}
      {paper?.document && <VisitPaperView d={paper.document} />}
      {paper?.receipt && <ReceiptView r={paper.receipt} />}
    </main>
  );
}

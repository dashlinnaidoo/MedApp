"use client";

import { useEffect, useState } from "react";
import { api, formatDate, type Patient } from "@/lib/api";

/** Search box that finds patients by name, ID, phone or medical aid number. */
export default function PatientPicker({ onPick }: { onPick: (p: Patient) => void }) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<Patient[]>([]);

  useEffect(() => {
    if (q.trim().length < 2) { setResults([]); return; }
    const t = setTimeout(() => {
      api<Patient[]>(`/patients?q=${encodeURIComponent(q.trim())}`).then(setResults).catch(() => setResults([]));
    }, 250);
    return () => clearTimeout(t);
  }, [q]);

  return (
    <div>
      <input placeholder="Search by name, ID number, phone or medical aid number" value={q}
        onChange={(e) => setQ(e.target.value)} autoFocus />
      {results.length > 0 && (
        <table>
          <tbody>
            {results.map((p) => (
              <tr key={p.id}>
                <td>{p.first_name} {p.last_name}</td>
                <td className="muted">{formatDate(p.date_of_birth)}</td>
                <td className="muted">{p.id_number ?? ""}</td>
                <td><button className="small" onClick={() => { onPick(p); setQ(""); setResults([]); }}>Select</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

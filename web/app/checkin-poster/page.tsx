"use client";

import { useEffect, useState } from "react";
import StaffNav from "../StaffNav";
import { api } from "@/lib/api";
import { useStaff } from "@/lib/useStaff";

type Poster = { practice_name: string; url: string; size: number; path: string };

/** A page to print and put up at reception. Patients scan it to check in. */
export default function CheckInPoster() {
  const me = useStaff();
  const [p, setP] = useState<Poster | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { if (me) api<Poster>("/checkin-poster").then(setP).catch((e) => setError(e.message)); }, [me]);
  const onlyHere = p && /\/\/(localhost|127\.)/.test(p.url);
  return (
    <>
      <StaffNav me={me} />
      <main>
        <div className="no-print">
          <div className="page-head"><h1>Check-in poster</h1>
            <button onClick={() => window.print()} disabled={!p}>Print the poster</button></div>
          <p className="muted">Put it up where patients can reach it. They point their phone&apos;s camera at the code, sign in, and are checked in.</p>
          {onlyHere && <p className="alert" role="alert">This code only works on this computer. Whoever looks after MediFlow must set PUBLIC_WEB_URL to
            the address patients use, before you print it.</p>}
          {error && <p className="alert" role="alert">{error}</p>}
        </div>
        {p && (
          <article className="printable poster">
            <p className="poster-name">{p.practice_name}</p>
            <h2>Check in here</h2>
            <svg viewBox={`0 0 ${p.size} ${p.size}`} role="img" aria-label={`QR code for ${p.url}`} shapeRendering="crispEdges">
              <rect width={p.size} height={p.size} fill="#fff" /><path d={p.path} fill="#000" />
            </svg>
            <ol>
              <li>Point your phone&apos;s camera at the code and open the link.</li>
              <li>Sign in with your cellphone number, or type the check-in code from your booking message.</li>
              <li>Take a seat. Your phone shows when it is your turn.</li>
            </ol>
            <p>No phone? No problem: please speak to reception.</p>
          </article>
        )}
      </main>
    </>
  );
}

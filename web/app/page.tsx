"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, setToken } from "@/lib/api";

export default function StaffLogin() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mfa, setMfa] = useState("");
  const [error, setError] = useState("");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const { access_token } = await api<{ access_token: string }>("/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password, mfa_code: mfa || null }),
      }, null);
      setToken(access_token);
      const me = await api<{ role: string; must_set_up_mfa?: boolean }>("/auth/me");
      if (me.must_set_up_mfa) { router.push("/two-step"); return; }
      // Billing staff start on billing; everyone else on today's list.
      router.push(me.role === "billing_admin" ? "/billing" : "/reception");
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <div className="auth">
      <aside>
        <div className="brand" style={{ fontWeight: 700, fontSize: "1.2rem" }}>MediFlow</div>
        <div>
          <h1>Your practice, one calm screen.</h1>
          <p>Bookings, the waiting room, consultations and billing in one place, with the patient&apos;s
            history in front of you.</p>
        </div>
        <p style={{ fontSize: "0.95rem" }}>Patients sign in on the <a href="/portal" style={{ color: "#fff" }}>patient portal</a> or
          the MediFlow phone app.</p>
      </aside>
      <section>
        <form onSubmit={submit}>
          <h2 style={{ fontSize: "1.6rem" }}>Staff sign-in</h2>
          <label htmlFor="email">Work email</label>
          <input id="email" type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
          <label htmlFor="password">Password</label>
          <input id="password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          <label htmlFor="mfa">Authenticator code <span className="muted" style={{ fontWeight: 400 }}>(if you use two-step sign-in)</span></label>
          <input id="mfa" inputMode="numeric" autoComplete="one-time-code" maxLength={7} value={mfa} onChange={(e) => setMfa(e.target.value)} />
          {error && <p className="error" role="alert">{error}</p>}
          <p><button type="submit" style={{ width: "100%" }}>Sign in</button></p>
        </form>
      </section>
    </div>
  );
}

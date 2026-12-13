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
      const me = await api<{ role: string }>("/auth/me");
      // Billing staff start on billing; everyone else on today's list.
      router.push(me.role === "billing_admin" ? "/billing" : "/reception");
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <main style={{ maxWidth: 420 }}>
      <h1>MediFlow Practice</h1>
      <p className="muted">Staff sign-in</p>
      <form className="card" onSubmit={submit}>
        <label htmlFor="email">Email</label>
        <input id="email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
        <label htmlFor="password">Password</label>
        <input id="password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        <label htmlFor="mfa">Authenticator code (if enabled)</label>
        <input id="mfa" inputMode="numeric" value={mfa} onChange={(e) => setMfa(e.target.value)} />
        {error && <p className="error">{error}</p>}
        <p><button type="submit">Sign in</button></p>
      </form>
      <p className="muted">Patients: use the <a href="/portal">patient portal</a> or the MediFlow app.</p>
    </main>
  );
}

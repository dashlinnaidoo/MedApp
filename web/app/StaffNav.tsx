"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { CASHIER, CLINICAL, FRONT_DESK, nice, setToken, type Me } from "@/lib/api";

const LINKS: { href: string; text: string; roles: string[] }[] = [
  { href: "/reception", text: "Today", roles: FRONT_DESK },
  { href: "/book", text: "Book a visit", roles: FRONT_DESK },
  { href: "/patients", text: "Patients", roles: FRONT_DESK },
  { href: "/results", text: "Results", roles: [...CLINICAL, "system_admin"] },
  { href: "/billing", text: "Billing", roles: CASHIER },
  { href: "/staff", text: "Staff and hours", roles: ["practice_manager", "system_admin"] },
  { href: "/kiosk", text: "Check-in kiosk", roles: FRONT_DESK },
];

export default function StaffNav({ me }: { me: Me | null }) {
  const router = useRouter();
  const path = usePathname();
  const role = me?.role;
  return (
    <header className="top">
      <div className="brand"><i aria-hidden />MediFlow</div>
      <nav style={{ display: "contents" }}>
        {LINKS.filter((l) => !!role && l.roles.includes(role)).map((l) => (
          <Link key={l.href} className="nav" href={l.href}
            aria-current={path === l.href || (l.href !== "/reception" && path.startsWith(l.href)) ? "page" : undefined}>
            {l.text}
          </Link>
        ))}
      </nav>
      {me && (
        <div className="who">
          <strong>{me.full_name}</strong>
          <span>{nice(me.role)}</span><br />
          <a href="#" onClick={(e) => { e.preventDefault(); setToken(null); router.push("/"); }}>Sign out</a>
        </div>
      )}
    </header>
  );
}

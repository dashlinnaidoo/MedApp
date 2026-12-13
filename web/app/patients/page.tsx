"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import StaffNav from "../StaffNav";
import PatientPicker from "../PatientPicker";
import { useStaff } from "@/lib/useStaff";

export default function Patients() {
  const me = useStaff();
  const router = useRouter();
  return (
    <>
      <StaffNav me={me} />
      <main style={{ maxWidth: 820 }}>
        <div className="row"><h1>Patients</h1>
          <Link href="/patients/new" style={{ flex: "0 0 auto" }}><button>Register patient</button></Link></div>
        <div className="card"><PatientPicker onPick={(p) => router.push(`/patients/${p.id}`)} /></div>
      </main>
    </>
  );
}

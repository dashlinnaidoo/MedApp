"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, getToken, type Me } from "./api";

/** Loads the signed-in staff member, or sends them to the sign-in page (or to set up
 *  two-step sign-in, when the practice requires it). */
export function useStaff(): Me | null {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  useEffect(() => {
    if (!getToken()) { router.push("/"); return; }
    api<Me>("/auth/me").then((m) => (m.must_set_up_mfa ? router.push("/two-step") : setMe(m))).catch(() => router.push("/"));
  }, [router]);
  return me;
}

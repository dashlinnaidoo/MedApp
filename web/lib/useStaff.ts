"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, getToken, type Me } from "./api";

/** Loads the signed-in staff member, or sends them to the sign-in page. */
export function useStaff(): Me | null {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  useEffect(() => {
    if (!getToken()) { router.push("/"); return; }
    api<Me>("/auth/me").then(setMe).catch(() => router.push("/"));
  }, [router]);
  return me;
}

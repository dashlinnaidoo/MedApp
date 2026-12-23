"use client";

import { useEffect, useRef } from "react";

/**
 * Don't lose text when somebody leaves. Closing or reloading the page asks first. A link
 * inside MediFlow (also "Sign out") saves first, and only asks when that doesn't work.
 */
export function useLeaveWarning(unsaved: boolean, save: () => Promise<boolean>) {
  const latest = useRef({ unsaved, save });
  useEffect(() => { latest.current = { unsaved, save }; });
  useEffect(() => {
    const closing = (e: BeforeUnloadEvent) => { if (latest.current.unsaved) e.preventDefault(); };
    let going = false;
    const clicked = async (e: MouseEvent) => {
      const link = (e.target as Element | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
      if (!link || going || !latest.current.unsaved || link.target === "_blank" || e.ctrlKey || e.metaKey || e.shiftKey) return;
      e.preventDefault(); e.stopPropagation();
      if ((await latest.current.save()) || window.confirm("What you typed isn't saved. Leave this page and lose it?")) {
        going = true;
        link.click();
        going = false;
      }
    };
    window.addEventListener("beforeunload", closing);
    document.addEventListener("click", clicked, true);
    return () => { window.removeEventListener("beforeunload", closing); document.removeEventListener("click", clicked, true); };
  }, []);
}

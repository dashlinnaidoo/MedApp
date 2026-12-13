import { nice } from "@/lib/api";

/** Status pill coloured by meaning (see .pill.s-* in globals.css). */
export default function Pill({ s, prefix }: { s: string; prefix?: string }) {
  return <span className={`pill s-${s}`}>{prefix}{nice(s)}</span>;
}

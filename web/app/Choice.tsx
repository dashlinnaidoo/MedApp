"use client";

import { useState } from "react";

type Opt = string | { value: string; label: string };

const val = (o: Opt) => (typeof o === "string" ? o : o.value);
const lab = (o: Opt) => (typeof o === "string" ? o : o.label);

/**
 * A dropdown with an "Other…" choice that opens a text box, so common answers
 * are picked (and spelled the same way every time) but nothing is ruled out.
 * A saved value that isn't in the list shows as "Other" with the text filled in.
 */
export default function Choice({
  value, onChange, options, placeholder = "Choose…", other = true, id, required, ariaLabel,
}: {
  value: string; onChange: (v: string) => void; options: Opt[];
  placeholder?: string; other?: boolean; id?: string; required?: boolean; ariaLabel?: string;
}) {
  const known = options.some((o) => val(o) === value);
  const [typing, setTyping] = useState(!!value && !known);
  const showText = other && !known && (typing || !!value);
  return (
    <>
      <select id={id} aria-label={ariaLabel} required={required && !showText}
        value={showText ? "__other" : value}
        onChange={(e) => {
          if (e.target.value === "__other") { setTyping(true); onChange(""); }
          else { setTyping(false); onChange(e.target.value); }
        }}>
        <option value="">{placeholder}</option>
        {options.map((o) => <option key={val(o)} value={val(o)}>{lab(o)}</option>)}
        {other && <option value="__other">Other…</option>}
      </select>
      {showText && (
        <input style={{ marginTop: "0.4rem" }} aria-label={`${ariaLabel ?? "Other"}: type it`} autoFocus={!value}
          placeholder="Type it" value={value} required={required} onChange={(e) => onChange(e.target.value)} />
      )}
    </>
  );
}

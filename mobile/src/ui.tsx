import { useState, type ReactNode } from "react";
import { Pressable, StyleSheet, Text, TextInput, View, type TextInputProps } from "react-native";

/*
 * MediFlow visual language (shared with the web app).
 *
 * Typeface: Atkinson Hyperlegible, designed by the Braille Institute for low-vision
 * readers. Many patients are elderly, and clinicians read it at a glance.
 * Colour: clinical teal (design-system/mediflow-practice/MASTER.md, from UI UX Pro
 * Max's healthcare profile, darkened to pass 4.5:1 contrast) is the one bold colour,
 * used for actions and the check-in code. Status colours carry meaning only: amber
 * waiting, blue with a clinician, green done, red alerts.
 * System font scaling stays on, so phone accessibility settings apply.
 */

export const c = {
  ink: "#12333F",
  muted: "#4A5D66",
  paper: "#F3F7F9",
  surface: "#FFFFFF",
  line: "#D5E1E6",
  primary: "#0E7490",
  primaryTint: "#E6F4F7",
  waiting: "#9A6412",
  waitingTint: "#FDF3E1",
  withClinician: "#2459A6",
  withClinicianTint: "#E7EFFA",
  done: "#25704A",
  doneTint: "#E5F3EB",
  alert: "#B42318",
  alertTint: "#FDECEA",
};

export const f = {
  regular: "AtkinsonHyperlegible_400Regular",
  bold: "AtkinsonHyperlegible_700Bold",
};

export const STATUS: Record<string, { label: string; fg: string; bg: string }> = {
  booked: { label: "Booked", fg: c.muted, bg: c.paper },
  confirmed: { label: "Confirmed", fg: c.done, bg: c.doneTint },
  checked_in: { label: "Waiting", fg: c.waiting, bg: c.waitingTint },
  with_nurse: { label: "With nurse", fg: c.withClinician, bg: c.withClinicianTint },
  ready_for_doctor: { label: "Ready for doctor", fg: c.waiting, bg: c.waitingTint },
  with_doctor: { label: "With doctor", fg: c.withClinician, bg: c.withClinicianTint },
  completed: { label: "Seen", fg: c.done, bg: c.doneTint },
  cancelled: { label: "Cancelled", fg: c.muted, bg: c.paper },
  no_show: { label: "Didn't arrive", fg: c.alert, bg: c.alertTint },
};

export function StatusPill({ status }: { status: string }) {
  const st = STATUS[status] ?? { label: status, fg: c.muted, bg: c.paper };
  return (
    <View style={[s.pill, { backgroundColor: st.bg }]}>
      <Text style={[s.pillText, { color: st.fg }]}>{st.label}</Text>
    </View>
  );
}

type Variant = "primary" | "secondary" | "quiet" | "danger";

export function Button({ title, onPress, disabled, variant = "primary" }: {
  title: string; onPress: () => void; disabled?: boolean; variant?: Variant;
}) {
  return (
    <Pressable accessibilityRole="button" accessibilityState={{ disabled: !!disabled }}
      onPress={onPress} disabled={disabled}
      style={({ pressed }) => [s.button, s[`btn_${variant}`], disabled && { opacity: 0.45 },
        pressed && { opacity: 0.8 }]}>
      <Text style={[s.buttonText, s[`btnText_${variant}`]]}>{title}</Text>
    </Pressable>
  );
}

export function Field({ label, hint, ...input }: TextInputProps & { label: string; hint?: string }) {
  return (
    <View style={{ gap: 6 }}>
      <Text style={s.label}>{label}</Text>
      <TextInput placeholderTextColor={c.muted} accessibilityLabel={label} {...input}
        style={[s.input, input.multiline && { minHeight: 96, textAlignVertical: "top" }]} />
      {!!hint && <Text style={s.small}>{hint}</Text>}
    </View>
  );
}

type Opt = string | { value: string; label: string };

/**
 * The phone's version of a dropdown: a row of big tap targets, easy for
 * thumbs and for people who struggle with tiny pop-up lists. With `other`,
 * an "Other" chip opens a text box for anything not listed. Tapping the
 * chosen chip again clears it.
 */
export function Pick({ label, options, value, onChange, other }: {
  label: string; options: Opt[]; value: string; onChange: (v: string) => void; other?: boolean;
}) {
  const val = (o: Opt) => (typeof o === "string" ? o : o.value);
  const known = options.some((o) => val(o) === value);
  const [typing, setTyping] = useState(!!value && !known);
  const showOther = !!other && (typing || (!!value && !known));
  return (
    <View style={{ gap: 6 }}>
      <Text style={s.label}>{label}</Text>
      <View style={[s.row, { flexWrap: "wrap", gap: 8 }]} accessibilityRole="radiogroup" accessibilityLabel={label}>
        {options.map((o) => {
          const on = val(o) === value && !showOther;
          return (
            <Pressable key={val(o)} accessibilityRole="radio" accessibilityState={{ selected: on }}
              onPress={() => { setTyping(false); onChange(on ? "" : val(o)); }} style={[s.chip, on && s.chipOn]}>
              <Text style={[s.body, on && { color: "#fff" }]}>{typeof o === "string" ? o : o.label}</Text>
            </Pressable>
          );
        })}
        {other && (
          <Pressable accessibilityRole="radio" accessibilityState={{ selected: showOther }}
            onPress={() => { setTyping(true); if (known) onChange(""); }} style={[s.chip, showOther && s.chipOn]}>
            <Text style={[s.body, showOther && { color: "#fff" }]}>Other</Text>
          </Pressable>
        )}
      </View>
      {showOther && (
        <TextInput accessibilityLabel={`${label}: type it`} placeholder="Type it" placeholderTextColor={c.muted}
          value={value} onChangeText={onChange} style={s.input} autoFocus />
      )}
    </View>
  );
}

export function Section({ title, children, tone }: { title?: string; children: ReactNode; tone?: "alert" }) {
  return (
    <View style={[s.section, tone === "alert" && { backgroundColor: c.alertTint, borderColor: "#F3C3BE" }]}>
      {!!title && <Text style={[s.h3, tone === "alert" && { color: c.alert }]}>{title}</Text>}
      {children}
    </View>
  );
}

export function Header({ eyebrow, title, subtitle }: { eyebrow?: string; title: string; subtitle?: string }) {
  return (
    <View style={{ gap: 4, marginBottom: 8 }}>
      {!!eyebrow && <Text style={s.brand}>{eyebrow}</Text>}
      <Text style={s.h1}>{title}</Text>
      {!!subtitle && <Text style={s.muted}>{subtitle}</Text>}
    </View>
  );
}

export const s = StyleSheet.create({
  screen: { flex: 1, backgroundColor: c.paper },
  pad: { padding: 20, paddingBottom: 48, gap: 14 },
  brand: { fontFamily: f.bold, color: c.primary, fontSize: 16 },
  h1: { fontFamily: f.bold, fontSize: 28, lineHeight: 35, color: c.ink },
  h2: { fontFamily: f.bold, fontSize: 22, color: c.ink, marginTop: 12 },
  h3: { fontFamily: f.bold, fontSize: 19, color: c.ink },
  label: { fontFamily: f.bold, fontSize: 17, color: c.ink },
  body: { fontFamily: f.regular, fontSize: 18, lineHeight: 26, color: c.ink },
  bold: { fontFamily: f.bold, fontSize: 18, lineHeight: 26, color: c.ink },
  muted: { fontFamily: f.regular, fontSize: 17, lineHeight: 24, color: c.muted },
  small: { fontFamily: f.regular, fontSize: 15, color: c.muted },
  big: { fontFamily: f.bold, fontSize: 22, color: c.ink },
  code: { fontFamily: f.bold, letterSpacing: 3 },
  error: { fontFamily: f.regular, color: c.alert, fontSize: 17 },
  notice: { fontFamily: f.regular, color: c.ink, fontSize: 17, lineHeight: 24, backgroundColor: c.primaryTint,
    borderLeftWidth: 4, borderLeftColor: c.primary, padding: 12, borderRadius: 6 },
  link: { fontFamily: f.bold, color: c.primary, textDecorationLine: "underline" },
  input: { fontFamily: f.regular, backgroundColor: c.surface, borderWidth: 1.5, borderColor: c.line,
    borderRadius: 10, paddingHorizontal: 14, paddingVertical: 12, fontSize: 20, color: c.ink },
  section: { backgroundColor: c.surface, borderRadius: 14, padding: 16, gap: 10, borderWidth: 1, borderColor: c.line },
  row: { flexDirection: "row", alignItems: "center", gap: 10 },
  listItem: { backgroundColor: c.surface, borderRadius: 12, padding: 14, gap: 4, borderWidth: 1, borderColor: c.line,
    borderLeftWidth: 5 },
  pill: { alignSelf: "flex-start", borderRadius: 999, paddingHorizontal: 10, paddingVertical: 3 },
  pillText: { fontFamily: f.bold, fontSize: 14 },
  button: { borderRadius: 12, paddingVertical: 15, paddingHorizontal: 18, alignItems: "center", minHeight: 54,
    justifyContent: "center" },
  btn_primary: { backgroundColor: c.primary },
  btn_secondary: { backgroundColor: c.surface, borderWidth: 1.5, borderColor: c.primary },
  btn_quiet: { backgroundColor: "transparent" },
  btn_danger: { backgroundColor: c.surface, borderWidth: 1.5, borderColor: c.alert },
  buttonText: { fontFamily: f.bold, fontSize: 19 },
  btnText_primary: { color: "#fff" },
  btnText_secondary: { color: c.primary },
  btnText_quiet: { color: c.primary, textDecorationLine: "underline" },
  btnText_danger: { color: c.alert },
  chip: { backgroundColor: c.surface, borderWidth: 1.5, borderColor: c.line, borderRadius: 12,
    paddingVertical: 10, paddingHorizontal: 14, alignItems: "center", minWidth: 66 },
  chipOn: { backgroundColor: c.primary, borderColor: c.primary },
  ticket: { backgroundColor: c.primary, borderRadius: 18, padding: 20, gap: 6 },
  ticketText: { fontFamily: f.regular, color: "#E9E2F6", fontSize: 17 },
  ticketBig: { fontFamily: f.bold, color: "#fff", fontSize: 24 },
  ticketCode: { fontFamily: f.bold, color: "#fff", fontSize: 40, letterSpacing: 8 },
});

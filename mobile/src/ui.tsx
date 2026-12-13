import { Pressable, StyleSheet, Text } from "react-native";

// Designed for elderly patients too: large text and buttons, plain words,
// and system font scaling is left on so phone accessibility settings apply.

export function Button({ title, onPress, disabled, variant = "primary" }: {
  title: string; onPress: () => void; disabled?: boolean; variant?: "primary" | "secondary";
}) {
  return (
    <Pressable accessibilityRole="button" onPress={onPress} disabled={disabled}
      style={[s.button, variant === "secondary" && s.buttonSecondary, disabled && { opacity: 0.5 }]}>
      <Text style={[s.buttonText, variant === "secondary" && { color: "#1b1f24" }]}>{title}</Text>
    </Pressable>
  );
}

export const s = StyleSheet.create({
  screen: { flex: 1, backgroundColor: "#f6f7f9" },
  pad: { padding: 24, gap: 12 },
  brand: { color: "#0f6e6e", fontWeight: "700", fontSize: 18 },
  h1: { fontSize: 30, fontWeight: "700", color: "#1b1f24" },
  h2: { fontSize: 22, fontWeight: "600", marginTop: 8 },
  label: { fontSize: 18, fontWeight: "600", marginTop: 8 },
  body: { fontSize: 18, color: "#1b1f24" },
  big: { fontSize: 22, fontWeight: "600" },
  code: { fontWeight: "700", letterSpacing: 2 },
  error: { color: "#b42318", fontSize: 18 },
  input: { backgroundColor: "#fff", borderWidth: 1, borderColor: "#dde2e8", borderRadius: 8,
    padding: 14, fontSize: 22 },
  card: { backgroundColor: "#fff", borderRadius: 12, padding: 16, gap: 8, borderWidth: 1, borderColor: "#dde2e8" },
  button: { backgroundColor: "#0f6e6e", borderRadius: 10, paddingVertical: 16, alignItems: "center", minHeight: 56 },
  buttonSecondary: { backgroundColor: "#e8eef0" },
  dayChip: { backgroundColor: "#fff", borderWidth: 1, borderColor: "#dde2e8", borderRadius: 10,
    paddingVertical: 10, paddingHorizontal: 14, alignItems: "center", minWidth: 64 },
  dayChipOn: { backgroundColor: "#0f6e6e", borderColor: "#0f6e6e" },
  buttonText: { color: "#fff", fontSize: 20, fontWeight: "600" },
});

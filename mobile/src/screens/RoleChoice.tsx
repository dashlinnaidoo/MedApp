import { Pressable, Text, View } from "react-native";
import type { Mode } from "../api";
import { c, s } from "../ui";

function Choice({ title, text, onPress }: { title: string; text: string; onPress: () => void }) {
  return (
    <Pressable accessibilityRole="button" onPress={onPress}
      style={({ pressed }) => [s.section, { borderWidth: 1.5, borderColor: pressed ? c.jacaranda : c.line, padding: 20 }]}>
      <Text style={[s.h2, { marginTop: 0, color: c.jacaranda }]}>{title}</Text>
      <Text style={s.muted}>{text}</Text>
    </Pressable>
  );
}

export default function RoleChoice({ onChoose }: { onChoose: (m: Mode) => void }) {
  return (
    <View style={[s.pad, { flex: 1, justifyContent: "center", gap: 16 }]}>
      <View style={{ gap: 6, marginBottom: 12 }}>
        <Text style={s.brand}>MediFlow</Text>
        <Text style={s.h1}>Who&apos;s using this phone?</Text>
      </View>
      <Choice title="I'm a patient" onPress={() => onChoose("patient")}
        text="Book and change appointments, check in, and see your account and your family's." />
      <Choice title="I work at the practice" onPress={() => onChoose("doctor")}
        text="Doctors, nurses, reception and managers: today's patients, the waiting room, results and notes." />
    </View>
  );
}

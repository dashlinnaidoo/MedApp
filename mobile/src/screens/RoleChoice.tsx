import { Text, View } from "react-native";
import type { Mode } from "../api";
import { Button, s } from "../ui";

export default function RoleChoice({ onChoose }: { onChoose: (m: Mode) => void }) {
  return (
    <View style={[s.pad, { flex: 1, justifyContent: "center" }]}>
      <Text style={s.brand}>MediFlow</Text>
      <Text style={s.h1}>Welcome</Text>
      <Text style={s.body}>Who is using the app?</Text>
      <View style={{ height: 12 }} />
      <Button title="I'm a patient" onPress={() => onChoose("patient")} />
      <Text style={[s.body, { color: "#5b6573" }]}>Book appointments, see your account and manage your family.</Text>
      <View style={{ height: 12 }} />
      <Button title="I'm a doctor or nurse" variant="secondary" onPress={() => onChoose("doctor")} />
      <Text style={[s.body, { color: "#5b6573" }]}>See today's patients and the waiting room.</Text>
    </View>
  );
}

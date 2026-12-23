import { useEffect, useState } from "react";
import { ActivityIndicator, Linking, ScrollView, Text, View } from "react-native";
import { TIME_ZONE, WEB_URL, api, shortWhen } from "../api";
import type { Bill, BookAgain, Checkout, VisitPaper } from "../afterVisit";
import { DocCard, type Doc } from "../documents";
import { Button, Header, Section, c, s } from "../ui";
import { Ask } from "./Conversations";

const longDay = (iso: string) => new Date(iso).toLocaleDateString("en-ZA", {
  weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: TIME_ZONE });
const rands = (cents: number) => `R ${(cents / 100).toFixed(2)}`;
const reason = (e: unknown) => ((e as { status?: number }).status ? (e as Error).message
  : "We couldn't load this. Check your internet connection and try again.");

/** Everything about one visit: what was found, what to pay, the papers, and what is next. */
export default function VisitCheckout({ id, token, onBook, onRepeats, onAsked, onDone }: {
  id: string; token: string; onBook: (b: BookAgain) => void; onRepeats: () => void; onAsked: (conversationId: string) => void; onDone: () => void;
}) {
  const [v, setV] = useState<Checkout | null>(null);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Checkout>(`/portal/visits/${id}/checkout`, {}, token).then(setV).catch((e) => setError(reason(e)));
  }, [id, token]);

  if (asking && v) return <Ask token={token} aboutId={v.patient_id} onAsked={(d) => onAsked(d.id)} onBack={() => setAsking(false)} />;
  return (
    <ScrollView contentContainerStyle={s.pad}>
      <Header title={v?.kind === "repeat" ? "Repeat prescription" : "Your visit"}
        subtitle={v ? `${longDay(v.seen_on)}. ${v.patient_name}, ${v.kind === "repeat" ? "approved" : "seen"} by ${v.doctor_name}.` : undefined} />
      {!!error && <Text style={s.error} accessibilityRole="alert">{error}</Text>}
      {!v && !error && <ActivityIndicator color={c.primary} />}
      {!!v?.updated_at && <Text style={s.notice}>Updated {shortWhen(v.updated_at)}. The doctor changed something after the visit. This shows the latest.</Text>}
      {!!v?.summary && <Section title="What the doctor said"><Text style={s.body}>{v.summary}</Text></Section>}
      {!!v?.follow_up && (
        <Section title="What is next">
          <Text style={s.body}>{v.follow_up.booked_for ? `Your next visit is booked for ${shortWhen(v.follow_up.booked_for)}.`
            : v.follow_up.due ? `The doctor would like to see you again around ${longDay(`${v.follow_up.due}T10:00:00Z`)}.`
            : `Follow-up: ${v.follow_up.text}`}</Text>
          {!!v.follow_up.book && !v.follow_up.booked_for && <Button title="Book it" onPress={() => onBook(v.follow_up!.book!)} />}
        </Section>
      )}
      {v?.kind === "visit" && <WhatToPay bill={v.bill} />}
      {!!v?.medicines.length && (
        <Section title="Your medicine">
          {v.medicines.map((m, i) => (
            <View key={i}><Text style={s.body}>{m.line}</Text>{!!m.instructions && <Text style={s.muted}>{m.instructions}</Text>}</View>
          ))}
          <Button title="Ask for a repeat" variant="secondary" onPress={onRepeats} />
        </Section>
      )}
      {!!v?.documents.length && <Papers papers={v.documents} token={token} />}
      {!!v && (
        <Section title="Questions about this visit?">
          <Button title="Ask the practice" variant="secondary" onPress={() => setAsking(true)} />
        </Section>
      )}
      <Button title="Back" variant="quiet" onPress={onDone} />
    </ScrollView>
  );
}

const NO_BILL: Record<string, string> = {
  being_prepared: "The practice is still preparing your invoice. We'll show it here when it is ready.",
  no_charge: "There is no charge for this visit.",
  cancelled: "The invoice for this visit was cancelled. You don't owe anything for it.",
  other_account: "The invoice goes to the person who pays this account.",
};

function WhatToPay({ bill: b }: { bill: Bill }) {
  if (b.state !== "ready") return <Section title="What to pay"><Text style={s.body}>{NO_BILL[b.state]}</Text></Section>;
  const lines: [string, number][] = [[`Invoice ${b.number}`, b.total_cents], ["To be sent to your medical aid", b.to_send_cents],
    ["With your medical aid", b.with_medical_aid_cents], ["Paid", b.paid_cents]];
  return (
    <Section title="What to pay">
      <Text style={s.h1}>{rands(b.owed_cents)}</Text>
      <Text style={s.muted}>{b.owed_cents > 0 ? "Still to pay. Pay at reception by card, cash or EFT." : "Nothing to pay now."}
        {b.to_send_cents + b.with_medical_aid_cents > 0 ? " If your medical aid doesn't pay all of its part, we'll let you know." : ""}</Text>
      {lines.filter(([, n]) => n > 0).map(([k, n]) => (
        <View key={k} style={[s.row, { justifyContent: "space-between" }]}>
          <Text style={[s.body, { flexShrink: 1 }]}>{k}</Text><Text style={s.body}>{rands(n)}</Text>
        </View>
      ))}
    </Section>
  );
}

/** The invoice, prescription, certificate and receipts open in the phone's browser, to print, save or send on.
 *  Each time gets its own link, which works once. Scans open here. */
function Papers({ papers, token }: { papers: VisitPaper[]; token: string }) {
  const [busy, setBusy] = useState(false);
  const [scans, setScans] = useState<Doc[]>([]);
  const [error, setError] = useState("");
  const ids = papers.filter((p) => p.kind === "scan").map((p) => p.id).join();
  useEffect(() => {
    if (ids) api<Doc[]>("/portal/documents", {}, token).then((all) => setScans(all.filter((d) => ids.split(",").includes(d.id)))).catch(() => {});
  }, [ids, token]);
  async function open(p: VisitPaper) {
    setBusy(true); setError("");
    try {
      const { path } = await api<{ path: string }>("/portal/documents/link", { method: "POST", body: JSON.stringify({ kind: p.kind, id: p.id }) }, token);
      await Linking.openURL(WEB_URL + path);
    } catch (e) { setError((e as { status?: number }).status ? (e as Error).message : "We couldn't open the document. Check your internet connection and try again."); }
    finally { setBusy(false); }
  }
  return (
    <Section title="Documents">
      <Text style={s.muted}>They open in your phone&apos;s browser, where you can save, print or send them.</Text>
      {papers.filter((p) => p.kind !== "scan").map((p) => (
        <Button key={p.kind + p.id} title={p.title} variant="secondary" disabled={busy} onPress={() => open(p)} />
      ))}
      {scans.map((d) => <DocCard key={d.id} doc={d} token={token} filePath={`/portal/documents/${d.id}/file`} />)}
      {!!error && <Text style={s.error} accessibilityRole="alert">{error}</Text>}
    </Section>
  );
}

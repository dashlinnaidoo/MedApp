import type { Role } from "./api";

/** Messages between patients and the practice (see api/app/message_schemas.py). */
export type ChatMessage = {
  id: string; sender: "patient" | "staff" | "assistant"; sender_name: string; body: string;
  /** The screen its button opens. "emergency" is shown as an alert. */
  action: string | null; created_at: string;
};

export type Conversation = {
  id: string; patient_id: string; patient_name: string; topic: string; topic_label: string; clinical: boolean;
  status: "open" | "closed"; needs_staff: boolean; urgent: boolean; due_at: string | null;
  assigned_to_id: string | null; assigned_to_name: string; unread: number; last_message_at: string; preview: string;
};
export type ConversationDetail = Conversation & { reader_name: string; phone: string | null; messages: ChatMessage[] };

export type MyConversation = {
  id: string; patient_id: string; patient_name: string; topic: string; topic_label: string; status: "open" | "closed";
  waiting: boolean; unread: number; last_message_at: string; preview: string;
};
export type MyConversationDetail = MyConversation & { with_a_person: boolean; messages: ChatMessage[] };

export type Topic = { topic: string; label: string; clinical: boolean };
export type QuickButton = { choice: string; text: string };

export const MAX_MESSAGE = 2000;

/** Who may see a topic, in step with topics_for in api/app/conversations.py. */
export const canSeeTopic = (role: Role, t: { topic: string; clinical: boolean }) =>
  ["doctor", "nurse", "system_admin"].includes(role) || (role === "billing_admin" ? t.topic === "account" : !t.clinical);

/** Sent with each new message, so a double tap or a retry sends it once. */
export const newRequestId = () => `${Date.now()}-${Math.random().toString(36).slice(2)}`;

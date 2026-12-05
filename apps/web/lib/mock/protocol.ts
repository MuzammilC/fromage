import { roomMessageSchema } from "@/lib/room-protocol/generated";

export const CHAT_TOPIC = "chat";
export const MOCK_TOPIC = "mock";

// The generated schema validates with a refinement, so its inferred type is `any`.
// These types spell out the same messages for the UI; parsing still goes through the schema.
export type DrawCard = { item_id: string; candidate_brief: string };
export type Draw = { part: string; cards: DrawCard[] };
export type Phase = "draw" | "prep" | "part" | "ended";
export type MockState = {
  type: "state";
  phase: Phase;
  part: string | null;
  started_at: number;
  sent_at: number;
  deadline: number | null;
  draws: Draw[];
  chosen: Record<string, string>;
};
export type ExaminerTyping = { type: "examiner_typing"; typing: boolean };
export type FromAgent = MockState | ExaminerTyping;
export type FromCandidate =
  | { type: "choose_item"; part: string; item_id: string }
  | { type: "ready" }
  | { type: "typing" }
  | { type: "done" };

/** A `mock` topic payload from the agent, or null if it is not one we understand. */
export function parseFromAgent(payload: string): FromAgent | null {
  let json: unknown;
  try {
    json = JSON.parse(payload);
  } catch {
    return null;
  }
  const result = roomMessageSchema.safeParse(json);
  if (!result.success) return null;
  const message = result.data as FromAgent | FromCandidate;
  return message.type === "state" || message.type === "examiner_typing"
    ? message
    : null;
}

export function encode(message: FromCandidate): string {
  return JSON.stringify(message);
}

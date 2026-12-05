import { describe, expect, it } from "vitest";
import { roomMessageSchema } from "@/lib/room-protocol/generated";
import { encode, parseFromAgent, type FromCandidate } from "./protocol";

const state = {
  type: "state",
  phase: "draw",
  part: null,
  started_at: 1_000,
  sent_at: 1_050,
  deadline: null,
  draws: [
    {
      part: "monologue_suivi",
      cards: [{ item_id: "a", candidate_brief: "Parlez de votre logement." }],
    },
  ],
  chosen: {},
};

describe("parseFromAgent", () => {
  it("reads a state and examiner typing", () => {
    expect(parseFromAgent(JSON.stringify(state))).toEqual(state);
    expect(parseFromAgent('{"type":"examiner_typing","typing":true}')).toEqual({
      type: "examiner_typing",
      typing: true,
    });
  });

  it("ignores bad JSON, invalid messages and messages the browser sends", () => {
    expect(parseFromAgent("not json")).toBeNull();
    expect(parseFromAgent('{"type":"state"}')).toBeNull();
    expect(parseFromAgent('{"type":"ready"}')).toBeNull();
  });
});

describe("encode", () => {
  it("writes every Candidate message as valid protocol JSON", () => {
    const messages: FromCandidate[] = [
      { type: "choose_item", part: "monologue_suivi", item_id: "a" },
      { type: "ready" },
      { type: "typing" },
      { type: "done" },
    ];
    for (const m of messages) {
      expect(roomMessageSchema.safeParse(JSON.parse(encode(m))).success).toBe(
        true,
      );
    }
  });
});

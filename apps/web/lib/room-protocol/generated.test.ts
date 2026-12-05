import { describe, expect, it } from "vitest";
import { roomMessageSchema } from "./generated";

describe("room protocol", () => {
  it("accepts the Candidate's messages", () => {
    for (const message of [
      { type: "ready" },
      { type: "typing" },
      { type: "done" },
      { type: "choose_item", part: "monologue_suivi", item_id: "a2-x-001" },
    ]) {
      expect(roomMessageSchema.safeParse(message).success).toBe(true);
    }
  });

  it("accepts a state with Draw cards and rejects extra fields on a card", () => {
    const card = {
      item_id: "a2-x-001",
      candidate_brief: "Parlez de vos livres.",
    };
    const state = {
      type: "state",
      phase: "draw",
      part: null,
      started_at: 1_800_000_000_000,
      sent_at: 1_800_000_000_100,
      deadline: null,
      draws: [{ part: "monologue_suivi", cards: [card] }],
      chosen: {},
    };
    expect(roomMessageSchema.safeParse(state).success).toBe(true);
    const leaky = {
      ...state,
      draws: [
        {
          part: "monologue_suivi",
          cards: [{ ...card, examiner_only_data: {} }],
        },
      ],
    };
    expect(roomMessageSchema.safeParse(leaky).success).toBe(false);
  });
});

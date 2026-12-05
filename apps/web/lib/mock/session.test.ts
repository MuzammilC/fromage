import { describe, expect, it } from "vitest";
import { EXAMS } from "./exams";
import type { MockState } from "./protocol";
import {
  canType,
  examinerLeft,
  chosenCard,
  initialView,
  isListening,
  reduce,
  type Action,
  type View,
} from "./session";

const A2 = EXAMS[0];
const draws = [
  {
    part: "monologue_suivi",
    cards: [
      { item_id: "m1", candidate_brief: "Votre logement." },
      { item_id: "m2", candidate_brief: "Vos amis." },
    ],
  },
  {
    part: "exercice_en_interaction",
    cards: [
      { item_id: "i1", candidate_brief: "À la gare." },
      { item_id: "i2", candidate_brief: "Au restaurant." },
    ],
  },
];

function state(over: Partial<MockState>): MockState {
  return {
    type: "state",
    phase: "draw",
    part: null,
    started_at: 10_000,
    sent_at: 10_000,
    deadline: null,
    draws,
    chosen: {},
    ...over,
  };
}

const agent = (message: MockState, receivedAt = 10_100): Action => ({
  type: "agent",
  message,
  receivedAt,
});

function run(...actions: Action[]): View {
  return actions.reduce(reduce, initialView);
}

describe("Draw", () => {
  it("shows a pending choice until the agent confirms it", () => {
    const view = run({ type: "connected" }, agent(state({})), {
      type: "choose",
      part: "monologue_suivi",
      itemId: "m2",
    });
    expect(view.pending).toEqual({ monologue_suivi: "m2" });
    expect(chosenCard(view, "monologue_suivi")?.item_id).toBe("m2");

    const confirmed = reduce(
      view,
      agent(state({ chosen: { monologue_suivi: "m2" } }), 11_000),
    );
    expect(confirmed.pending).toEqual({});
    expect(chosenCard(confirmed, "monologue_suivi")?.item_id).toBe("m2");
  });

  it("keeps the first choice for a Part", () => {
    const view = run(
      agent(state({})),
      { type: "choose", part: "monologue_suivi", itemId: "m1" },
      { type: "choose", part: "monologue_suivi", itemId: "m2" },
    );
    expect(view.pending).toEqual({ monologue_suivi: "m1" });
  });
});

describe("clock offset", () => {
  it("is measured from when the agent sent each state, keeping the smallest sample", () => {
    const view = run(
      agent(state({ sent_at: 10_000 }), 10_300),
      agent(state({ sent_at: 40_000 }), 40_450),
    );
    expect(view.offset).toBe(300);
    const prep = reduce(
      view,
      agent(
        state({ phase: "prep", sent_at: 50_000, deadline: 650_000 }),
        50_120,
      ),
    );
    expect(prep.offset).toBe(120);
  });

  it("ignores how long ago the phase started, which includes the agent's own work", () => {
    // The phase started at 10 000 but the agent only sent the state at 12 000.
    const view = run(
      agent(state({ started_at: 10_000, sent_at: 12_000 }), 12_100),
    );
    expect(view.offset).toBe(100);
  });
});

describe("stale states", () => {
  it("does not roll back to a state sent before the one it holds", () => {
    const prep = state({ phase: "prep", sent_at: 20_000, deadline: 620_000 });
    const view = run(
      agent(prep),
      agent(state({ phase: "draw", sent_at: 15_000 })),
    );
    expect(view.mock).toEqual(prep);
  });

  it("does not undo the end of the Mock", () => {
    const ended = state({ phase: "ended", sent_at: 90_000 });
    const view = run(
      agent(ended),
      agent(state({ phase: "part", part: "monologue_suivi", sent_at: 80_000 })),
    );
    expect(view.mock?.phase).toBe("ended");
  });

  it("accepts a state sent at the same time as the one it holds", () => {
    const view = run(
      agent(state({ sent_at: 10_000 })),
      agent(state({ sent_at: 10_000, chosen: { monologue_suivi: "m1" } })),
    );
    expect(view.mock?.chosen).toEqual({ monologue_suivi: "m1" });
  });
});

describe("a message that did not reach the agent", () => {
  it("takes back a choice so the Candidate can choose again", () => {
    const view = run(agent(state({})), {
      type: "choose",
      part: "monologue_suivi",
      itemId: "m1",
    });
    const failed = reduce(view, {
      type: "send_failed",
      message: { type: "choose_item", part: "monologue_suivi", item_id: "m1" },
    });
    expect(failed.pending).toEqual({});
    expect(failed.sendFailed).toBe(true);
    const again = reduce(failed, {
      type: "choose",
      part: "monologue_suivi",
      itemId: "m2",
    });
    expect(again.pending).toEqual({ monologue_suivi: "m2" });
  });

  it("takes back ready and done", () => {
    const prep = run(agent(state({ phase: "prep", deadline: 610_000 })), {
      type: "ready",
    });
    expect(
      reduce(prep, { type: "send_failed", message: { type: "ready" } })
        .readySent,
    ).toBe(false);
    const part = run(agent(state({ phase: "part", part: "monologue_suivi" })), {
      type: "done",
      part: "monologue_suivi",
    });
    expect(
      reduce(part, { type: "send_failed", message: { type: "done" } }).doneIn,
    ).toBeNull();
  });

  it("clears the failure notice when the next state arrives", () => {
    const failed = reduce(run(agent(state({}))), {
      type: "send_failed",
      message: { type: "ready" },
    });
    expect(reduce(failed, agent(state({ sent_at: 11_000 }))).sendFailed).toBe(
      false,
    );
  });
});

describe("Prep Time", () => {
  it("remembers that the Candidate is ready until the phase changes", () => {
    const prep = run(agent(state({ phase: "prep", deadline: 610_000 })), {
      type: "ready",
    });
    expect(prep.readySent).toBe(true);
    const part = reduce(
      prep,
      agent(
        state({ phase: "part", part: "entretien_dirige", started_at: 20_000 }),
      ),
    );
    expect(part.readySent).toBe(false);
  });
});

describe("Live Parts", () => {
  const live = (part: string) =>
    run(
      { type: "connected" },
      { type: "examiner_presence", here: true },
      agent(
        state({ phase: "part", part, started_at: 20_000, deadline: 140_000 }),
      ),
    );

  it("lets the Candidate type only during a Part with the Examiner present", () => {
    expect(canType(live("entretien_dirige"))).toBe(true);
    expect(canType(run({ type: "connected" }, agent(state({}))))).toBe(false);
    expect(
      canType(
        reduce(live("entretien_dirige"), {
          type: "examiner_presence",
          here: false,
        }),
      ),
    ).toBe(false);
  });

  it("listens in the monologue until the Candidate is done", () => {
    const view = live("monologue_suivi");
    expect(isListening(view, A2)).toBe(true);
    expect(
      isListening(reduce(view, { type: "done", part: "monologue_suivi" }), A2),
    ).toBe(false);
  });

  it("stops listening once the Examiner starts asking follow-up questions", () => {
    const view = reduce(live("monologue_suivi"), {
      type: "agent",
      message: { type: "examiner_typing", typing: true },
      receivedAt: 0,
    });
    expect(view.examinerTyping).toBe(true);
    expect(isListening(view, A2)).toBe(false);
  });

  it("never listens in an interactive Part", () => {
    expect(isListening(live("entretien_dirige"), A2)).toBe(false);
  });

  it("shows the chosen brief during its Part", () => {
    const view = run(
      agent(state({ chosen: { monologue_suivi: "m1" } })),
      agent(
        state({
          phase: "part",
          part: "monologue_suivi",
          started_at: 20_000,
          chosen: { monologue_suivi: "m1", exercice_en_interaction: "i2" },
        }),
      ),
    );
    expect(chosenCard(view, "monologue_suivi")?.candidate_brief).toBe(
      "Votre logement.",
    );
    expect(chosenCard(view, "entretien_dirige")).toBeUndefined();
  });
});

describe("End", () => {
  it("clears the typing indicator when the Mock ends", () => {
    const view = run(
      agent(state({ phase: "part", part: "exercice_en_interaction" })),
      {
        type: "agent",
        message: { type: "examiner_typing", typing: true },
        receivedAt: 0,
      },
      agent(state({ phase: "ended", started_at: 30_000 })),
    );
    expect(view.mock?.phase).toBe("ended");
    expect(view.examinerTyping).toBe(false);
  });
});

describe("Examiner leaving", () => {
  it("counts as a stopped Mock once the Mock has started", () => {
    const started = run(
      { type: "connected" },
      { type: "examiner_presence", here: true },
      agent(state({})),
    );
    expect(examinerLeft(started)).toBe(false);
    expect(
      examinerLeft(reduce(started, { type: "examiner_presence", here: false })),
    ).toBe(true);
  });

  it("does not count before the Examiner has joined", () => {
    expect(examinerLeft(run({ type: "connected" }))).toBe(false);
  });
});

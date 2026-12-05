// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EXAMS } from "@/lib/mock/exams";
import { Mock } from "./mock";

/** A stand-in for the LiveKit room that the test can push messages into. */
const room = vi.hoisted(() => {
  type Handler = (
    reader: { readAll: () => Promise<string> },
    participant: { identity: string },
  ) => Promise<void>;
  const state = {
    handlers: new Map<string, Handler>(),
    listeners: new Map<string, () => void>(),
    remote: new Map<string, { isAgent: boolean }>(),
    sendText: vi.fn(),
  };
  return state;
});

vi.mock("livekit-client", () => ({
  RoomEvent: {
    Disconnected: "disconnected",
    ParticipantConnected: "participantConnected",
    ParticipantDisconnected: "participantDisconnected",
  },
  Room: class {
    remoteParticipants = room.remote;
    localParticipant = { sendText: room.sendText };
    registerTextStreamHandler(topic: string, handler: never) {
      room.handlers.set(topic, handler);
    }
    on(event: string, listener: () => void) {
      room.listeners.set(event, listener);
    }
    async connect() {}
    async disconnect() {}
  },
}));

vi.mock("next/link", () => ({
  default: ({
    href,
    children,
  }: {
    href: string;
    children: React.ReactNode;
  }) => <a href={href}>{children}</a>,
}));

const draws = [
  {
    part: "monologue_suivi",
    cards: [
      { item_id: "m1", candidate_brief: "Parlez de votre logement." },
      { item_id: "m2", candidate_brief: "Parlez de vos amis." },
    ],
  },
];

let sentAt = 1_000;
function state(over: Record<string, unknown>) {
  sentAt += 1_000;
  return {
    type: "state",
    phase: "draw",
    part: null,
    started_at: sentAt,
    sent_at: sentAt,
    deadline: null,
    draws,
    chosen: {},
    ...over,
  };
}

/** The agent sends a message on the `mock` topic. */
async function fromAgent(message: object) {
  await act(async () => {
    await room.handlers.get("mock")!(
      { readAll: async () => JSON.stringify(message) },
      { identity: "agent" },
    );
  });
}

/** What the browser has sent to the agent on the `mock` topic, parsed. */
function sentControl() {
  return room.sendText.mock.calls
    .filter(([, options]) => options?.topic === "mock")
    .map(([text]) => JSON.parse(text));
}

async function startMock() {
  room.remote.set("agent", { isAgent: true });
  render(<Mock sessionId="s1" exam={EXAMS[0]} />);
  await waitFor(() => expect(room.listeners.size).toBeGreaterThan(0));
  await waitFor(() => expect(screen.queryByText("Connecting…")).toBeNull());
}

beforeEach(() => {
  room.handlers.clear();
  room.listeners.clear();
  room.remote.clear();
  room.sendText.mockReset().mockResolvedValue(undefined);
  vi.stubEnv("NEXT_PUBLIC_LIVEKIT_URL", "wss://example.test");
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ ok: true, json: async () => ({ token: "t" }) })),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("Draw", () => {
  it("sends the choice and shows it as kept", async () => {
    await startMock();
    await fromAgent(state({}));
    fireEvent.click(screen.getAllByText("Keep this one")[0]);
    expect(sentControl()).toEqual([
      { type: "choose_item", part: "monologue_suivi", item_id: "m1" },
    ]);
    expect(screen.getByText("Kept")).toBeTruthy();
  });

  it("lets the Candidate choose again when the choice did not go through", async () => {
    await startMock();
    await fromAgent(state({}));
    room.sendText.mockRejectedValueOnce(new Error("offline"));
    fireEvent.click(screen.getAllByText("Keep this one")[0]);
    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
    expect(screen.queryByText("Kept")).toBeNull();
    fireEvent.click(screen.getAllByText("Keep this one")[1]);
    await waitFor(() => expect(screen.getByText("Kept")).toBeTruthy());
    expect(sentControl().at(-1)).toEqual({
      type: "choose_item",
      part: "monologue_suivi",
      item_id: "m2",
    });
  });
});

describe("Prep Time", () => {
  it("sends ready, and offers it again if it did not go through", async () => {
    await startMock();
    await fromAgent(
      state({
        phase: "prep",
        deadline: Date.now() + 600_000,
        chosen: { monologue_suivi: "m1" },
      }),
    );
    room.sendText.mockRejectedValueOnce(new Error("offline"));
    fireEvent.click(screen.getByText("I'm ready"));
    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
    expect((screen.getByText("I'm ready") as HTMLButtonElement).disabled).toBe(
      false,
    );
    fireEvent.click(screen.getByText("I'm ready"));
    await waitFor(() =>
      expect(sentControl()).toContainEqual({ type: "ready" }),
    );
  });
});

describe("a Part", () => {
  const part = (key: string) =>
    state({
      phase: "part",
      part: key,
      deadline: Date.now() + 120_000,
      chosen: { monologue_suivi: "m1" },
    });

  it("sends done from the monologue and hides the listening banner", async () => {
    await startMock();
    await fromAgent(part("monologue_suivi"));
    fireEvent.click(screen.getByText("J'ai terminé"));
    expect(sentControl()).toContainEqual({ type: "done" });
    expect(screen.queryByText("J'ai terminé")).toBeNull();
  });

  it("sends typing at most once a second while the Candidate types", async () => {
    await startMock();
    await fromAgent(part("entretien_dirige"));
    const input = screen.getByLabelText("Your answer");
    for (const value of ["b", "bo", "bon", "bonj", "bonjo"])
      fireEvent.change(input, { target: { value } });
    expect(sentControl().filter((m) => m.type === "typing")).toHaveLength(1);
  });

  it("sends the answer on the chat topic and keeps the draft if it fails", async () => {
    await startMock();
    await fromAgent(part("entretien_dirige"));
    const input = screen.getByLabelText("Your answer") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "Bonjour" } });
    room.sendText.mockReset().mockRejectedValueOnce(new Error("offline"));
    fireEvent.click(screen.getByText("Send"));
    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
    expect(input.value).toBe("Bonjour");
    room.sendText.mockResolvedValue(undefined);
    fireEvent.click(screen.getByText("Send"));
    await waitFor(() => expect(input.value).toBe(""));
    expect(room.sendText).toHaveBeenLastCalledWith("Bonjour", {
      topic: "chat",
    });
  });
});

describe("a state that arrives late", () => {
  it("does not take the Candidate back to an earlier phase", async () => {
    await startMock();
    const draw = state({});
    await fromAgent(state({ phase: "prep", deadline: Date.now() + 600_000 }));
    await fromAgent(draw);
    expect(screen.getByText("I'm ready")).toBeTruthy();
    expect(screen.queryByText("Keep this one")).toBeNull();
  });
});

describe("waiting for the Examiner", () => {
  it("offers a new Mock when no state ever arrives", async () => {
    vi.useFakeTimers();
    try {
      room.remote.set("agent", { isAgent: true });
      render(<Mock sessionId="s1" exam={EXAMS[0]} />);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(0);
      });
      expect(screen.queryByText("Start a new Mock")).toBeNull();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(21_000);
      });
      expect(screen.getByText("Start a new Mock")).toBeTruthy();
    } finally {
      vi.useRealTimers();
    }
  });
});

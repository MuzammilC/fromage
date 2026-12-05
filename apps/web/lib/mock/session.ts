import { updateOffset } from "./clock";
import type { ExamChoice } from "./exams";
import { partInfo } from "./exams";
import type { DrawCard, FromAgent, FromCandidate, MockState } from "./protocol";

/**
 * What the Candidate's browser knows about a Mock. The agent owns the Mock: this only
 * mirrors its last `state`, plus what the Candidate has just asked for and not yet seen confirmed.
 */
export type Speaker = "you" | "examiner" | "other";
export type ChatLine = { from: Speaker; text: string };

export type View = {
  connection: "connecting" | "connected" | "lost";
  examinerHere: boolean;
  mock: MockState | null;
  /** Browser clock minus agent clock, in ms, once a state has been seen. */
  offset: number | null;
  lines: ChatLine[];
  examinerTyping: boolean;
  /** Choices sent but not yet in `mock.chosen`. */
  pending: Record<string, string>;
  readySent: boolean;
  /** The Part in which the Candidate pressed "J'ai terminé". */
  doneIn: string | null;
  /** The Part in which the Examiner has started a reply (ends the listening stretch). */
  examinerRepliedIn: string | null;
  /** Set when a message to the agent did not go through; cleared by the next state. */
  sendFailed: boolean;
};

export type Action =
  | { type: "connected" }
  | { type: "lost" }
  | { type: "examiner_presence"; here: boolean }
  | { type: "agent"; message: FromAgent; receivedAt: number }
  | { type: "line"; line: ChatLine }
  | { type: "choose"; part: string; itemId: string }
  | { type: "ready" }
  | { type: "done"; part: string }
  | { type: "send_failed"; message: FromCandidate };

export const initialView: View = {
  connection: "connecting",
  examinerHere: false,
  mock: null,
  offset: null,
  lines: [],
  examinerTyping: false,
  pending: {},
  readySent: false,
  doneIn: null,
  examinerRepliedIn: null,
  sendFailed: false,
};

export function reduce(view: View, action: Action): View {
  switch (action.type) {
    case "connected":
      return { ...view, connection: "connected" };
    case "lost":
      return { ...view, connection: "lost", examinerTyping: false };
    case "examiner_presence":
      return { ...view, examinerHere: action.here };
    case "line":
      return { ...view, lines: [...view.lines, action.line] };
    case "choose":
      if (view.mock?.chosen[action.part] || view.pending[action.part])
        return view;
      return {
        ...view,
        pending: { ...view.pending, [action.part]: action.itemId },
      };
    case "ready":
      return { ...view, readySent: true };
    case "done":
      return { ...view, doneIn: action.part };
    case "send_failed":
      return undoSend(view, action.message);
    case "agent": {
      const { message, receivedAt } = action;
      if (message.type === "examiner_typing") {
        const part = view.mock?.phase === "part" ? view.mock.part : null;
        return {
          ...view,
          examinerTyping: message.typing,
          examinerRepliedIn:
            message.typing && part ? part : view.examinerRepliedIn,
        };
      }
      // The agent sends the whole state after every change, so a state older than the one we
      // hold is stale (for example it overtook a newer one) and must not roll the screen back.
      if (view.mock && message.sent_at < view.mock.sent_at) return view;
      const pending = Object.fromEntries(
        Object.entries(view.pending).filter(([part]) => !message.chosen[part]),
      );
      return {
        ...view,
        mock: message,
        pending,
        offset: updateOffset(view.offset, receivedAt, message.sent_at),
        sendFailed: false,
        readySent: message.phase === "prep" ? view.readySent : false,
        examinerTyping: message.phase === "ended" ? false : view.examinerTyping,
      };
    }
  }
}

/** Takes back what the Candidate did on screen when the message for it never reached the agent. */
function undoSend(view: View, message: FromCandidate): View {
  switch (message.type) {
    case "choose_item": {
      const pending = Object.fromEntries(
        Object.entries(view.pending).filter(([part]) => part !== message.part),
      );
      return { ...view, pending, sendFailed: true };
    }
    case "ready":
      return { ...view, readySent: false, sendFailed: true };
    case "done":
      return { ...view, doneIn: null, sendFailed: true };
    case "typing":
      return view; // a lost typing signal only costs the agent one measurement
  }
}

/** The card the Candidate kept (or is keeping) for a Part, if that Part had a Draw. */
export function chosenCard(view: View, part: string): DrawCard | undefined {
  const id = view.mock?.chosen[part] ?? view.pending[part];
  const draw = view.mock?.draws.find((d) => d.part === part);
  return draw?.cards.find((c) => c.item_id === id);
}

/** In a listen-only Part, the Examiner listens until the Candidate is done or the Examiner asks. */
export function isListening(view: View, exam: ExamChoice): boolean {
  const mock = view.mock;
  if (mock?.phase !== "part" || mock.part === null) return false;
  return (
    partInfo(exam, mock.part)?.turnMode === "listen_only" &&
    view.doneIn !== mock.part &&
    view.examinerRepliedIn !== mock.part
  );
}

/** The Candidate may type only during a Part, once connected and with the Examiner present. */
export function canType(view: View): boolean {
  return (
    view.connection === "connected" &&
    view.examinerHere &&
    view.mock?.phase === "part"
  );
}

/** The Examiner left after the Mock started, so no more state will come: the Mock has stopped. */
export function examinerLeft(view: View): boolean {
  return (
    view.mock !== null && view.mock.phase !== "ended" && !view.examinerHere
  );
}

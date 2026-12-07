"use client";

import { Room, RoomEvent } from "livekit-client";
import Link from "next/link";
import { useEffect, useReducer, useRef, useState } from "react";
import { partInfo, type ExamChoice } from "@/lib/mock/exams";
import {
  CHAT_TOPIC,
  MOCK_TOPIC,
  encode,
  parseFromAgent,
  type FromCandidate,
} from "@/lib/mock/protocol";
import {
  canType,
  chosenCard,
  examinerLeft,
  initialView,
  isListening,
  reduce,
  type Action,
} from "@/lib/mock/session";
import { TYPING_INTERVAL_MS, createThrottle } from "@/lib/mock/throttle";
import {
  ChatLog,
  DrawScreen,
  EndScreen,
  PartScreen,
  PrepScreen,
  type Brief,
} from "./phases";

/** How long to wait for the Examiner's first state before offering a way out. */
const WAIT_FOR_EXAMINER_MS = 20_000;

export function Mock({
  sessionId,
  exam,
}: {
  sessionId: string;
  exam: ExamChoice;
}) {
  const roomRef = useRef<Room | null>(null);
  const [view, dispatch] = useReducer(reduce, initialView);
  const [draft, setDraft] = useState("");
  const [sendError, setSendError] = useState(false);
  const [typingThrottle] = useState(() => createThrottle(TYPING_INTERVAL_MS));

  useEffect(() => {
    const room = new Room();
    roomRef.current = room;
    let cancelled = false;

    room.registerTextStreamHandler(CHAT_TOPIC, async (reader, participant) => {
      const text = await reader.readAll();
      const fromAgent = room.remoteParticipants.get(
        participant.identity,
      )?.isAgent;
      dispatch({
        type: "line",
        line: { from: fromAgent ? "examiner" : "other", text },
      });
    });
    room.registerTextStreamHandler(MOCK_TOPIC, async (reader, participant) => {
      const payload = await reader.readAll();
      if (!room.remoteParticipants.get(participant.identity)?.isAgent) return;
      const message = parseFromAgent(payload);
      if (message) dispatch({ type: "agent", message, receivedAt: Date.now() });
    });
    room.on(
      RoomEvent.Disconnected,
      () => !cancelled && dispatch({ type: "lost" }),
    );
    const syncExaminer = () =>
      !cancelled &&
      dispatch({
        type: "examiner_presence",
        here: [...room.remoteParticipants.values()].some((p) => p.isAgent),
      });
    room.on(RoomEvent.ParticipantConnected, syncExaminer);
    room.on(RoomEvent.ParticipantDisconnected, syncExaminer);

    (async () => {
      try {
        const res = await fetch("/api/livekit/token", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ sessionId }),
        });
        if (!res.ok) throw new Error(`token request failed: ${res.status}`);
        const { token } = await res.json();
        const url = process.env.NEXT_PUBLIC_LIVEKIT_URL;
        if (!url) throw new Error("NEXT_PUBLIC_LIVEKIT_URL is not set");
        await room.connect(url, token);
        if (!cancelled) {
          dispatch({ type: "connected" });
          syncExaminer();
        }
      } catch {
        if (!cancelled) dispatch({ type: "lost" });
      }
    })();

    return () => {
      cancelled = true;
      void room.disconnect();
    };
  }, [sessionId]);

  const ended = view.mock?.phase === "ended";

  // A reload can land on a Session the agent has not yet marked abandoned: no state will come.
  const [waitedLong, setWaitedLong] = useState(false);
  const waiting = view.connection === "connected" && !view.mock;
  useEffect(() => {
    if (!waiting) return;
    const timer = setTimeout(() => setWaitedLong(true), WAIT_FOR_EXAMINER_MS);
    return () => clearTimeout(timer);
  }, [waiting]);

  // Leaving the page ends the Mock (the agent marks it abandoned), so warn before that happens.
  useEffect(() => {
    if (!view.mock || ended) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [view.mock, ended]);

  /** Sends a message to the agent; if it does not go through, the screen takes the action back. */
  async function sendControl(message: FromCandidate) {
    try {
      const room = roomRef.current;
      if (!room) throw new Error("not connected");
      await room.localParticipant.sendText(encode(message), {
        topic: MOCK_TOPIC,
      });
    } catch {
      dispatch({ type: "send_failed", message });
    }
  }

  /** Shows the Candidate's action straight away, then tells the agent. */
  function act(action: Action, message: FromCandidate) {
    dispatch(action);
    void sendControl(message);
  }

  const choose = (part: string, itemId: string) =>
    act(
      { type: "choose", part, itemId },
      { type: "choose_item", part, item_id: itemId },
    );
  const ready = () => act({ type: "ready" }, { type: "ready" });
  const done = (part: string) => act({ type: "done", part }, { type: "done" });

  function onDraftChange(value: string) {
    setDraft(value);
    if (value && typingThrottle(Date.now()))
      void sendControl({ type: "typing" });
  }

  async function send(e: React.FormEvent) {
    e.preventDefault();
    const text = draft.trim();
    const room = roomRef.current;
    if (!text || !room || !canType(view)) return;
    try {
      await room.localParticipant.sendText(text, { topic: CHAT_TOPIC });
    } catch {
      setSendError(true); // keep the draft so the Candidate can send it again
      return;
    }
    setSendError(false);
    dispatch({ type: "line", line: { from: "you", text } });
    setDraft("");
  }

  if (ended) return <EndScreen sessionId={sessionId} />;

  const status =
    view.connection === "lost"
      ? "The connection was lost, so this Mock has stopped. Start a new one to try again."
      : examinerLeft(view)
        ? "The Examiner left, so this Mock has stopped. Start a new one to try again."
        : view.connection === "connecting"
          ? "Connecting…"
          : !view.examinerHere || !view.mock
            ? waitedLong
              ? "The Examiner has not joined. This Mock may have already stopped."
              : "Waiting for the Examiner to join…"
            : null;

  const mock = view.mock;
  const offset = view.offset ?? 0;
  const name = (key: string) => partInfo(exam, key)?.name ?? key;
  const chat = (
    <>
      <ChatLog lines={view.lines} examinerTyping={view.examinerTyping} />
      {mock?.phase === "part" && (
        <form onSubmit={send} className="row">
          <input
            value={draft}
            onChange={(e) => onDraftChange(e.target.value)}
            aria-label="Your answer"
            disabled={!canType(view)}
          />
          <button type="submit" disabled={!canType(view) || !draft.trim()}>
            Send
          </button>
        </form>
      )}
    </>
  );

  let screen = null;
  if (mock?.phase === "draw") {
    screen = (
      <>
        <DrawScreen
          draws={mock.draws}
          chosen={{ ...view.pending, ...mock.chosen }}
          partName={name}
          onChoose={choose}
        />
        {chat}
      </>
    );
  } else if (mock?.phase === "prep") {
    const briefs: Brief[] = mock.draws.flatMap((d) => {
      const card = chosenCard(view, d.part);
      return card
        ? [{ part: d.part, partName: name(d.part), text: card.candidate_brief }]
        : [];
    });
    screen = (
      <>
        <PrepScreen
          briefs={briefs}
          deadline={mock.deadline}
          offset={offset}
          readySent={view.readySent}
          onReady={ready}
        />
        {chat}
      </>
    );
  } else if (mock?.phase === "part" && mock.part) {
    const part = mock.part;
    screen = (
      <PartScreen
        partName={name(part)}
        brief={chosenCard(view, part)?.candidate_brief}
        deadline={mock.deadline}
        offset={offset}
        listening={isListening(view, exam)}
        onDone={() => done(part)}
      >
        {chat}
      </PartScreen>
    );
  }

  return (
    <>
      <p className="hint">{exam.label}</p>
      {status && <p role="status">{status}</p>}
      {waitedLong && !view.mock && (
        <p>
          <Link href="/session">Start a new Mock</Link>
        </p>
      )}
      {(view.sendFailed || sendError) && (
        <p role="alert">
          That did not reach the Examiner. Check your connection and try again.
        </p>
      )}
      {screen}
    </>
  );
}

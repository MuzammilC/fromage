"use client";

import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { formatClock, remainingMs } from "@/lib/mock/clock";
import type { ChatLine } from "@/lib/mock/session";
import type { Draw } from "@/lib/mock/protocol";

/** Counts down to a deadline in agent time. At zero it waits for the agent to move on. */
export function Countdown({
  deadline,
  offset,
  label,
}: {
  deadline: number;
  offset: number;
  label: string;
}) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(id);
  }, []);
  const left = remainingMs(deadline, now, offset);
  return (
    <p className="timer" role="timer" aria-label={label}>
      {formatClock(left)}
    </p>
  );
}

export function DrawScreen({
  draws,
  chosen,
  partName,
  onChoose,
}: {
  draws: Draw[];
  /** The kept or pending Item for each Part. */
  chosen: Record<string, string>;
  partName: (key: string) => string;
  onChoose: (part: string, itemId: string) => void;
}) {
  return (
    <section aria-label="Draw" className="stack">
      <h2>Draw</h2>
      <p className="hint">
        For each Part, read the Items and keep one. You cannot change your
        choice.
      </p>
      {draws.map((draw) => {
        const kept = chosen[draw.part];
        return (
          <fieldset key={draw.part} className="stack">
            <legend>{partName(draw.part)}</legend>
            {draw.cards.map((card) => (
              <article
                key={card.item_id}
                className={
                  kept === card.item_id
                    ? "card kept"
                    : kept
                      ? "card dim"
                      : "card"
                }
              >
                <p>{card.candidate_brief}</p>
                {kept === card.item_id ? (
                  <p className="hint">Kept</p>
                ) : (
                  <button
                    type="button"
                    disabled={Boolean(kept)}
                    onClick={() => onChoose(draw.part, card.item_id)}
                  >
                    Keep this one
                  </button>
                )}
              </article>
            ))}
          </fieldset>
        );
      })}
    </section>
  );
}

export type Brief = { part: string; partName: string; text: string };

export function PrepScreen({
  briefs,
  deadline,
  offset,
  readySent,
  onReady,
}: {
  briefs: Brief[];
  deadline: number | null;
  offset: number;
  readySent: boolean;
  onReady: () => void;
}) {
  return (
    <section aria-label="Prep Time" className="stack">
      <h2>Prep Time</h2>
      {deadline !== null && (
        <Countdown deadline={deadline} offset={offset} label="Prep Time left" />
      )}
      <p className="hint">
        Prepare the Items you kept. The Parts start when the time is up, or
        earlier if you are ready.
      </p>
      {briefs.map((b) => (
        <article key={b.part} className="card">
          <h3>{b.partName}</h3>
          <p>{b.text}</p>
        </article>
      ))}
      <button type="button" onClick={onReady} disabled={readySent}>
        {readySent ? "Starting…" : "I'm ready"}
      </button>
    </section>
  );
}

export function PartScreen({
  partName,
  brief,
  deadline,
  offset,
  listening,
  onDone,
  children,
}: {
  partName: string;
  brief?: string;
  deadline: number | null;
  offset: number;
  listening: boolean;
  onDone: () => void;
  children: ReactNode;
}) {
  return (
    <section aria-label={partName} className="stack">
      <div className="row spread">
        <h2>{partName}</h2>
        {deadline !== null && (
          <Countdown
            deadline={deadline}
            offset={offset}
            label={`${partName} time left`}
          />
        )}
      </div>
      {brief && (
        <article className="card">
          <p>{brief}</p>
        </article>
      )}
      {listening && (
        <div className="row spread listening" role="status">
          <p>The Examiner is listening. Write your monologue.</p>
          <button type="button" onClick={onDone}>
            J&apos;ai terminé
          </button>
        </div>
      )}
      {children}
    </section>
  );
}

export function EndScreen({ sessionId }: { sessionId: string }) {
  return (
    <section aria-label="End" className="stack">
      <h2>The Mock is over</h2>
      <p>Your Transcript is saved and your Mock is being graded.</p>
      <Link href={`/session/${sessionId}/report`}>See your report</Link>
      <Link href="/session">Back to the start</Link>
    </section>
  );
}

const LABELS = {
  you: "You",
  examiner: "Examiner",
  other: "Other",
} as const;

export function ChatLog({
  lines,
  examinerTyping,
}: {
  lines: ChatLine[];
  examinerTyping: boolean;
}) {
  return (
    <>
      <ul className="messages" aria-label="Chat">
        {lines.map((m, i) => (
          <li key={i}>
            <strong>{LABELS[m.from]}:</strong> {m.text}
          </li>
        ))}
      </ul>
      {examinerTyping && (
        <p className="hint" role="status">
          The Examiner is writing…
        </p>
      )}
    </>
  );
}

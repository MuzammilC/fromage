/**
 * Timers show the deadlines the agent sends. The browser never ends a phase: at zero the
 * timer just stays at 0:00 until the agent's next state arrives.
 */

/**
 * How far the browser clock is ahead of the agent's, from the moment a state was sent.
 * `sentAt` is stamped by the agent as it sends, so a sample holds only network delay (not the
 * agent's own work before sending), and delay only ever makes it larger: the smallest sample
 * is the best one.
 */
export function updateOffset(
  current: number | null,
  receivedAt: number,
  sentAt: number,
): number {
  const sample = receivedAt - sentAt;
  return current === null ? sample : Math.min(current, sample);
}

/** Milliseconds left until `deadline` (server time), never below zero. */
export function remainingMs(
  deadline: number,
  browserNow: number,
  offset: number,
): number {
  return Math.max(0, deadline - (browserNow - offset));
}

/** `m:ss`, rounding up so the timer reads 0:00 only once the time is really up. */
export function formatClock(ms: number): string {
  const total = Math.ceil(Math.max(0, ms) / 1000);
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

/**
 * Lets an action through at most once per `intervalMs`. Used for typing activity, so the agent
 * hears about it about once a second while the Candidate types (Relance measures silence).
 */
export function createThrottle(intervalMs: number) {
  let last = -Infinity;
  return (now: number): boolean => {
    if (now - last < intervalMs) return false;
    last = now;
    return true;
  };
}

export const TYPING_INTERVAL_MS = 1000;

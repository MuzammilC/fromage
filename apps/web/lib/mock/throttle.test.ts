import { describe, expect, it } from "vitest";
import { TYPING_INTERVAL_MS, createThrottle } from "./throttle";

describe("createThrottle", () => {
  it("lets the first call through, then at most one per interval", () => {
    const allow = createThrottle(1000);
    const sent = [0, 100, 500, 999, 1000, 1500, 2100, 2200].filter(allow);
    expect(sent).toEqual([0, 1000, 2100]);
  });

  it("sends typing activity about once a second while typing", () => {
    const allow = createThrottle(TYPING_INTERVAL_MS);
    // A keystroke every 50 ms for 5 seconds.
    const keystrokes = Array.from({ length: 100 }, (_, i) => i * 50);
    expect(keystrokes.filter(allow)).toHaveLength(5);
  });
});

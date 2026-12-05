import { describe, expect, it } from "vitest";
import { formatClock, remainingMs, updateOffset } from "./clock";

describe("updateOffset", () => {
  it("takes the first sample as it is", () => {
    expect(updateOffset(null, 10_250, 10_000)).toBe(250);
  });

  it("keeps the smallest sample, since delay only ever adds to it", () => {
    expect(updateOffset(250, 20_900, 20_000)).toBe(250);
    expect(updateOffset(250, 20_100, 20_000)).toBe(100);
  });

  it("handles a browser clock that is behind the agent's", () => {
    expect(updateOffset(null, 9_000, 10_000)).toBe(-1_000);
  });
});

describe("remainingMs", () => {
  it("counts down to the agent's deadline, corrected for clock offset", () => {
    // The browser is 2 s ahead: at browser time 12 000 the agent is at 10 000.
    expect(remainingMs(70_000, 12_000, 2_000)).toBe(60_000);
  });

  it("stops at zero and does not go negative", () => {
    expect(remainingMs(10_000, 50_000, 0)).toBe(0);
  });
});

describe("formatClock", () => {
  it("shows minutes and seconds", () => {
    expect(formatClock(600_000)).toBe("10:00");
    expect(formatClock(65_000)).toBe("1:05");
  });

  it("rounds up, so 0:00 means the time is really up", () => {
    expect(formatClock(1)).toBe("0:01");
    expect(formatClock(0)).toBe("0:00");
  });
});

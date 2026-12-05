import { describe, expect, it } from "vitest";
import { landingFor } from "./landing";

describe("landingFor", () => {
  it("runs an in-progress Session of a known exam", () => {
    expect(landingFor("in_progress", "delf-a2-tp@1")).toBe("run");
  });

  it("shows the end of a completed Session", () => {
    expect(landingFor("completed", "delf-a2-tp@1")).toBe("ended");
  });

  it("explains an abandoned Session", () => {
    expect(landingFor("abandoned", "delf-a2-tp@1")).toBe("stopped");
  });

  it("explains the old reference, whatever the agent marked the Session", () => {
    expect(landingFor("in_progress", "delf-a2@1")).toBe("old_format");
    expect(landingFor("abandoned", "delf-a2@1")).toBe("old_format");
  });
});

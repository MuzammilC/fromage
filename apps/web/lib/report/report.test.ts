import { describe, expect, it } from "vitest";
import {
  buildReport,
  levelOf,
  type DistributionRow,
  type JudgementRow,
} from "./report";

const ev = (quote: string, turn_seq = 1) => ({
  quote,
  turn_seq,
  timestamp: "2026-01-01T12:00:00+00:00",
});

const judgement = (over: Partial<JudgementRow> = {}): JudgementRow => ({
  criterion_key: "lexique",
  sample: 0,
  band: 2,
  evidence: [ev("j'habite à Lyon")],
  missing: [],
  flagged: false,
  ...over,
});

const distribution = (
  over: Partial<DistributionRow> = {},
): DistributionRow => ({
  criterion_key: "lexique",
  n: 3,
  modal_band: 2,
  spread: 0,
  ...over,
});

const done = {
  jobStatus: "done" as const,
  judgements: [judgement()],
  distributions: [distribution()],
  level: "A2",
};

describe("levelOf", () => {
  it("reads the Level from the Exam Definition ref", () => {
    expect(levelOf("delf-a2-tp@1")).toBe("A2");
    expect(levelOf("delf-a1-tp@3")).toBe("A1");
  });

  it("falls back to a generic name for an unknown ref", () => {
    expect(levelOf("mystery@1")).toBe("the target Level");
  });
});

describe("buildReport states", () => {
  it.each(["pending", "running"] as const)(
    "waits while the job is %s",
    (jobStatus) => {
      expect(buildReport({ ...done, jobStatus }).kind).toBe("in_progress");
    },
  );

  it("waits when the job does not exist yet", () => {
    expect(buildReport({ ...done, jobStatus: null }).kind).toBe("in_progress");
  });

  it("reports a failed job", () => {
    expect(buildReport({ ...done, jobStatus: "failed" }).kind).toBe("failed");
  });

  it("treats a finished job with nothing stored as failed", () => {
    expect(
      buildReport({ ...done, judgements: [], distributions: [] }).kind,
    ).toBe("failed");
  });
});

describe("buildReport criteria", () => {
  function criterion(input = done) {
    const report = buildReport(input);
    if (report.kind !== "ready") throw new Error("not ready");
    return report.criteria[0];
  }

  it("shows the Modal Band named against the Level", () => {
    const c = criterion();
    expect(c.key).toBe("lexique");
    expect(c.label).toBe("Vocabulary (lexique)");
    expect(c.band).toBe(2);
    expect(c.bandLabel).toBe("At A2");
  });

  it.each([
    [0, "Not answered, or too little French to rate"],
    [1, "Below A2"],
    [3, "Above A2"],
  ])("names Band %i", (band, label) => {
    const c = criterion({
      ...done,
      distributions: [distribution({ modal_band: band })],
      judgements: [judgement({ band })],
    });
    expect(c.bandLabel).toBe(label);
  });

  it("quotes Evidence from the Judgements that gave the Modal Band, each quote once", () => {
    const c = criterion({
      ...done,
      judgements: [
        judgement({
          sample: 0,
          evidence: [ev("j'habite à Lyon", 1), ev("je mange")],
        }),
        judgement({
          sample: 1,
          band: 3,
          evidence: [ev("une autre phrase", 4)],
        }),
        judgement({ sample: 2, evidence: [ev("j'habite à Lyon", 1)] }),
      ],
    });
    expect(c.evidence.map((e) => e.quote)).toEqual([
      "j'habite à Lyon",
      "je mange",
    ]);
    expect(c.evidence[0].turn).toBe(1);
    expect(c.unverified).toBe(false);
  });

  it("marks a Band with no verified Evidence", () => {
    const c = criterion({
      ...done,
      judgements: [judgement({ evidence: [], flagged: true })],
    });
    expect(c.evidence).toEqual([]);
    expect(c.unverified).toBe(true);
  });

  it("lists what is missing, once each", () => {
    const c = criterion({
      ...done,
      judgements: [
        judgement({ sample: 0, missing: ["connecteurs", "variété"] }),
        judgement({ sample: 1, missing: ["connecteurs"] }),
      ],
    });
    expect(c.missing).toEqual(["connecteurs", "variété"]);
  });

  it("flags Judgements that disagreed with each other", () => {
    expect(criterion().disagreed).toBe(false);
    expect(
      criterion({ ...done, distributions: [distribution({ spread: 2 })] })
        .disagreed,
    ).toBe(true);
  });

  it("ignores Evidence in a shape it does not expect", () => {
    const c = criterion({
      ...done,
      judgements: [
        judgement({
          evidence: [ev("bonne phrase"), { quote: 5 }, null, "text"] as never,
        }),
      ],
    });
    expect(c.evidence.map((e) => e.quote)).toEqual(["bonne phrase"]);
  });
});

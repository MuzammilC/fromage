/**
 * What the Report page shows, worked out from the rows the Grader stored: the grading job's
 * status, each Judgement and each Band Distribution. No React and no Supabase here, so the
 * rules are tested on their own.
 */
export type JobStatus = "pending" | "running" | "done" | "failed";

export type JudgementRow = {
  criterion_key: string;
  sample: number;
  band: number;
  /** `[{quote, turn_seq, timestamp}]`, jsonb from the database. */
  evidence: unknown;
  missing: unknown;
  flagged: boolean;
};

export type DistributionRow = {
  criterion_key: string;
  n: number;
  modal_band: number;
  spread: number;
};

export type EvidenceView = { quote: string; turn: number };

export type CriterionView = {
  key: string;
  label: string;
  band: number;
  bandLabel: string;
  evidence: EvidenceView[];
  missing: string[];
  /** The Band rests on no quote that was found in the Transcript. */
  unverified: boolean;
  /** The Judge's samples did not agree on the Band. */
  disagreed: boolean;
};

export type ReportView =
  | { kind: "in_progress" }
  | { kind: "failed" }
  | { kind: "ready"; criteria: CriterionView[] };

const LABELS: Record<string, string> = {
  lexique: "Vocabulary (lexique)",
};

const MAX_EVIDENCE = 5;

/** `delf-a2-tp@1` is a Level A2 exam. */
export function levelOf(examRef: string): string {
  const match = /-(a1|a2|b1|b2|c1|c2)(?:-|@)/i.exec(examRef);
  return match ? match[1].toUpperCase() : "the target Level";
}

function bandLabel(band: number, level: string): string {
  switch (band) {
    case 0:
      return "Not answered, or too little French to rate";
    case 1:
      return `Below ${level}`;
    case 2:
      return `At ${level}`;
    default:
      return `Above ${level}`;
  }
}

function evidenceOf(value: unknown): EvidenceView[] {
  if (!Array.isArray(value)) return [];
  const out: EvidenceView[] = [];
  for (const item of value) {
    if (
      item &&
      typeof item === "object" &&
      typeof (item as { quote?: unknown }).quote === "string" &&
      typeof (item as { turn_seq?: unknown }).turn_seq === "number"
    ) {
      const { quote, turn_seq } = item as { quote: string; turn_seq: number };
      out.push({ quote, turn: turn_seq });
    }
  }
  return out;
}

function stringsOf(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((v): v is string => typeof v === "string")
    : [];
}

function unique<T>(items: T[], key: (item: T) => string): T[] {
  const seen = new Set<string>();
  return items.filter((item) => {
    const k = key(item);
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
}

export function buildReport(input: {
  jobStatus: JobStatus | null;
  judgements: JudgementRow[];
  distributions: DistributionRow[];
  level: string;
}): ReportView {
  const { jobStatus, judgements, distributions, level } = input;
  if (
    jobStatus === null ||
    jobStatus === "pending" ||
    jobStatus === "running"
  ) {
    return { kind: "in_progress" };
  }
  if (jobStatus === "failed" || distributions.length === 0) {
    return { kind: "failed" };
  }
  const criteria = distributions.map((d): CriterionView => {
    // The Report shows the Modal Band, and the quotes of the samples that gave it.
    const agreeing = judgements
      .filter(
        (j) => j.criterion_key === d.criterion_key && j.band === d.modal_band,
      )
      .sort((a, b) => a.sample - b.sample);
    const evidence = unique(
      agreeing.flatMap((j) => evidenceOf(j.evidence)),
      (e) => e.quote,
    ).slice(0, MAX_EVIDENCE);
    return {
      key: d.criterion_key,
      label: LABELS[d.criterion_key] ?? d.criterion_key.replaceAll("_", " "),
      band: d.modal_band,
      bandLabel: bandLabel(d.modal_band, level),
      evidence,
      missing: unique(
        agreeing.flatMap((j) => stringsOf(j.missing)),
        (m) => m,
      ),
      unverified: evidence.length === 0,
      disagreed: d.spread >= 2,
    };
  });
  return { kind: "ready", criteria };
}

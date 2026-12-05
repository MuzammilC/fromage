/**
 * The Exam Definitions a Candidate can start a Mock with, and how the UI names their Parts.
 * The Parts mirror `content/exams/*.yaml`; `exams.test.ts` checks they agree.
 */
export type TurnMode = "interactive" | "listen_only";
export type PartInfo = { key: string; name: string; turnMode: TurnMode };
export type ExamChoice = {
  ref: string;
  label: string;
  /** What the Candidate should expect, shown on the start page. */
  summary: string;
  parts: PartInfo[];
};

export const EXAMS: readonly ExamChoice[] = [
  {
    ref: "delf-a2-tp@1",
    label: "A2 speaking mock, DELF format",
    summary:
      "About 20 minutes: a Draw, 10 minutes of Prep Time, then three Parts.",
    parts: [
      {
        key: "entretien_dirige",
        name: "Entretien dirigé",
        turnMode: "interactive",
      },
      {
        key: "monologue_suivi",
        name: "Monologue suivi",
        turnMode: "listen_only",
      },
      {
        key: "exercice_en_interaction",
        name: "Exercice en interaction",
        turnMode: "interactive",
      },
    ],
  },
];

export const DEFAULT_EXAM_REF = EXAMS[0].ref;

export function examFor(ref: string): ExamChoice | undefined {
  return EXAMS.find((e) => e.ref === ref);
}

export function partInfo(exam: ExamChoice, key: string): PartInfo | undefined {
  return exam.parts.find((p) => p.key === key);
}

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { parse } from "yaml";
import { describe, expect, it } from "vitest";
import { parseExamDefinition } from "@/lib/exam-definition";
import { DEFAULT_EXAM_REF, EXAMS, examFor } from "./exams";

const contentDir = fileURLToPath(
  new URL("../../../../content/exams/", import.meta.url),
);

describe("EXAMS", () => {
  it.each(EXAMS)("$ref matches its Exam Definition in content/", (exam) => {
    const [id] = exam.ref.split("@");
    const definition = parseExamDefinition(
      parse(readFileSync(`${contentDir}${id}.yaml`, "utf8")),
    );
    expect(`${definition.id}@${definition.version}`).toBe(exam.ref);
    expect(
      exam.parts.map((p) => ({ key: p.key, turnMode: p.turnMode })),
    ).toEqual(
      definition.parts.map((p) => ({ key: p.key, turnMode: p.turn_mode })),
    );
  });

  it("offers the A2 mock by default", () => {
    expect(DEFAULT_EXAM_REF).toBe("delf-a2-tp@1");
  });

  it("does not know the old reference, so old Sessions are handled as such", () => {
    expect(examFor("delf-a2@1")).toBeUndefined();
  });
});

import { examFor } from "./exams";

export type SessionStatus = "in_progress" | "completed" | "abandoned";
export type Landing = "run" | "ended" | "stopped" | "old_format";

/**
 * What the Session page shows for a Session row. An unknown reference (for example the old
 * `delf-a2@1`) comes first: the agent marks those Sessions abandoned without running them.
 */
export function landingFor(status: SessionStatus, examRef: string): Landing {
  if (status === "completed") return "ended";
  if (!examFor(examRef)) return "old_format";
  return status === "in_progress" ? "run" : "stopped";
}

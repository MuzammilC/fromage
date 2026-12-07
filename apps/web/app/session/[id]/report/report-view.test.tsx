import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { ReportView } from "@/lib/report/report";
import { Report } from "./report-view";

vi.mock("./auto-refresh", () => ({ AutoRefresh: () => <i data-refresh /> }));

const ready: ReportView = {
  kind: "ready",
  criteria: [
    {
      key: "lexique",
      label: "Vocabulary (lexique)",
      band: 2,
      bandLabel: "At A2",
      evidence: [{ quote: "j'habite à Lyon", turn: 3 }],
      missing: ["connecteurs"],
      unverified: false,
      disagreed: false,
    },
  ],
};

function html(report: ReportView) {
  return renderToStaticMarkup(<Report report={report} />);
}

describe("Report", () => {
  it("shows the Band with its quoted Evidence", () => {
    const out = html(ready);
    expect(out).toContain("Vocabulary (lexique)");
    expect(out).toContain("Band 2: At A2");
    expect(out).toContain("j&#x27;habite à Lyon");
    expect(out).toContain("turn 3");
    expect(out).toContain("connecteurs");
  });

  it("says it is an estimate", () => {
    expect(html(ready)).toContain("not an official result");
  });

  it("says when a Band has no checkable Evidence", () => {
    const report: ReportView = {
      kind: "ready",
      criteria: [{ ...ready.criteria[0], evidence: [], unverified: true }],
    };
    const out = html(report);
    expect(out).toContain("has no Evidence");
    expect(out).not.toContain("<h4>Evidence</h4>");
  });

  it("warns when the Judge's readings varied", () => {
    const report: ReportView = {
      kind: "ready",
      criteria: [{ ...ready.criteria[0], disagreed: true }],
    };
    expect(html(report)).toContain("less certain");
  });

  it("shows a status and keeps refreshing while grading is in progress", () => {
    const out = html({ kind: "in_progress" });
    expect(out).toContain("Grading in progress");
    expect(out).toContain("data-refresh");
  });

  it("shows an alert and stops refreshing when grading failed", () => {
    const out = html({ kind: "failed" });
    expect(out).toContain("Grading failed");
    expect(out).toContain('role="alert"');
    expect(out).not.toContain("data-refresh");
    expect(out).toContain("Start a new Mock");
  });
});

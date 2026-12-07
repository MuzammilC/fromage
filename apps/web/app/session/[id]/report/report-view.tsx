import Link from "next/link";
import type { CriterionView, ReportView } from "@/lib/report/report";
import { AutoRefresh } from "./auto-refresh";

function Criterion({ criterion }: { criterion: CriterionView }) {
  return (
    <article className="card" aria-label={criterion.label}>
      <h3>{criterion.label}</h3>
      <p>
        <strong>
          Band {criterion.band}: {criterion.bandLabel}
        </strong>
      </p>
      {criterion.disagreed && (
        <p className="hint">
          The Judge&apos;s Judgements varied between readings, so treat this
          Band as less certain.
        </p>
      )}
      {criterion.unverified ? (
        <p className="hint">
          No quote could be checked against your Transcript, so this Band has no
          Evidence.
        </p>
      ) : (
        <>
          <h4>Evidence</h4>
          <ul>
            {criterion.evidence.map((e) => (
              <li key={e.quote}>
                <q lang="fr">{e.quote}</q>{" "}
                <span className="hint">(turn {e.turn})</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {criterion.missing.length > 0 && (
        <>
          <h4>What would help</h4>
          <ul>
            {criterion.missing.map((m) => (
              <li key={m}>{m}</li>
            ))}
          </ul>
        </>
      )}
    </article>
  );
}

export function Report({ report }: { report: ReportView }) {
  switch (report.kind) {
    case "in_progress":
      return (
        <section aria-label="Grading in progress" className="stack">
          <h2>Grading in progress</h2>
          <p role="status">
            Your Mock is being graded. This page updates by itself, usually
            within a minute.
          </p>
          <AutoRefresh />
        </section>
      );
    case "failed":
      return (
        <section aria-label="Grading failed" className="stack">
          <h2>Grading failed</h2>
          <p role="alert">
            Something went wrong while grading this Mock, so there is no Report.
          </p>
          <Link href="/session">Start a new Mock</Link>
        </section>
      );
    case "ready":
      return (
        <section aria-label="Report" className="stack">
          <h2>Report</h2>
          <p className="hint">
            An estimate from an AI Judge, not an official result. For now only
            vocabulary is rated.
          </p>
          {report.criteria.map((c) => (
            <Criterion key={c.key} criterion={c} />
          ))}
          <Link href="/session">Start a new Mock</Link>
        </section>
      );
  }
}

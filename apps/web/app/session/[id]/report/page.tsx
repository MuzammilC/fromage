import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";
import {
  buildReport,
  levelOf,
  type DistributionRow,
  type JobStatus,
  type JudgementRow,
} from "@/lib/report/report";
import { createClient } from "@/lib/supabase/server";
import { Report } from "./report-view";

async function ReportView({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const supabase = await createClient();
  // Row-level security hides other Users' Sessions, so a stranger gets a 404.
  const { data: session } = await supabase
    .from("sessions")
    .select("id, status, exam_definition_ref")
    .eq("id", id)
    .maybeSingle();
  if (!session) notFound();
  // A Session that has not been completed has nothing to grade.
  if (session.status !== "completed") redirect(`/session/${id}`);

  const [job, judgements, distributions] = await Promise.all([
    supabase
      .from("grading_jobs")
      .select("status")
      .eq("session_id", id)
      .maybeSingle(),
    supabase
      .from("judgements")
      .select("criterion_key, sample, band, evidence, missing, flagged")
      .eq("session_id", id),
    supabase
      .from("band_distributions")
      .select("criterion_key, n, modal_band, spread")
      .eq("session_id", id),
  ]);
  // A read that errors must not look like "no Judgements", which would show "failed".
  if (job.error || judgements.error || distributions.error) {
    throw new Error("Could not load the Report");
  }

  const report = buildReport({
    jobStatus: (job.data?.status ?? null) as JobStatus | null,
    judgements: (judgements.data ?? []) as JudgementRow[],
    distributions: (distributions.data ?? []) as DistributionRow[],
    level: levelOf(session.exam_definition_ref),
  });
  return <Report report={report} />;
}

export default function ReportPage(props: PageProps<"/session/[id]/report">) {
  return (
    <>
      <h1>Mock report</h1>
      <Suspense fallback={<p>Loading…</p>}>
        <ReportView params={props.params} />
      </Suspense>
    </>
  );
}

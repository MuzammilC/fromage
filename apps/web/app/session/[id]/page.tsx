import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { examFor } from "@/lib/mock/exams";
import { createClient } from "@/lib/supabase/server";
import { Mock } from "./mock";
import { EndScreen } from "./phases";

async function SessionView({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const supabase = await createClient();
  // Row-level security hides other Users' Sessions, so a stranger gets a 404.
  const { data } = await supabase
    .from("sessions")
    .select("id, status, exam_definition_ref")
    .eq("id", id)
    .maybeSingle();
  if (!data) notFound();

  if (data.status === "completed") return <EndScreen />;
  if (data.status !== "in_progress") {
    return (
      <section className="stack">
        <p>
          This Mock was stopped before the end, so it cannot be resumed. Leaving
          or reloading the page during a Mock ends it.
        </p>
        <Link href="/session">Start a new Mock</Link>
      </section>
    );
  }
  // Sessions started before the Exam Definition was renamed (for example `delf-a2@1`)
  // point at no exam the agent knows, so they cannot run.
  if (!examFor(data.exam_definition_ref)) {
    return (
      <section className="stack">
        <p>
          This Session uses an older exam format that is no longer available.
          Start a new Mock instead.
        </p>
        <Link href="/session">Start a new Mock</Link>
      </section>
    );
  }
  return <Mock sessionId={data.id} examRef={data.exam_definition_ref} />;
}

export default function SessionPage(props: PageProps<"/session/[id]">) {
  return (
    <>
      <h1>Mock</h1>
      <Suspense fallback={<p>Loading…</p>}>
        <SessionView params={props.params} />
      </Suspense>
    </>
  );
}

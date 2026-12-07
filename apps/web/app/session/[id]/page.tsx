import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { examFor } from "@/lib/mock/exams";
import { landingFor } from "@/lib/mock/landing";
import { createClient } from "@/lib/supabase/server";
import { Mock } from "./mock";
import { EndScreen } from "./phases";

function DeadEnd({ children }: { children: React.ReactNode }) {
  return (
    <section className="stack">
      <p>{children}</p>
      <Link href="/session">Start a new Mock</Link>
    </section>
  );
}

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

  const exam = examFor(data.exam_definition_ref);
  switch (landingFor(data.status, data.exam_definition_ref)) {
    case "ended":
      return <EndScreen sessionId={data.id} />;
    case "old_format":
      return (
        <DeadEnd>
          This Session uses an older exam format that is no longer available.
          Start a new Mock instead.
        </DeadEnd>
      );
    case "stopped":
      return (
        <DeadEnd>
          This Mock was stopped before the end, so it cannot be resumed. Leaving
          or reloading the page during a Mock ends it.
        </DeadEnd>
      );
    case "run":
      return <Mock sessionId={data.id} exam={exam!} />;
  }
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

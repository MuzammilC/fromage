import { Suspense } from "react";
import { logOut, startSession } from "../actions";
import { DEFAULT_EXAM_REF, EXAMS } from "@/lib/mock/exams";
import { createClient } from "@/lib/supabase/server";

async function Account() {
  const supabase = await createClient();
  const { data } = await supabase.auth.getUser();
  return <p>Signed in as {data.user?.email}</p>;
}

export default function StartSessionPage() {
  return (
    <>
      <h1>Ready when you are</h1>
      <Suspense>
        <Account />
      </Suspense>
      <form action={startSession} className="stack">
        <fieldset className="stack">
          <legend>Choose an exam format</legend>
          {EXAMS.map((exam) => (
            <label key={exam.ref} className="choice">
              <input
                type="radio"
                name="exam"
                value={exam.ref}
                defaultChecked={exam.ref === DEFAULT_EXAM_REF}
                required
              />
              <span>
                {exam.label}
                <span className="hint"> {exam.summary}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <p className="hint">
          Stay on the page until the end: leaving ends the Mock.
        </p>
        <button type="submit">Start the Mock</button>
      </form>
      <form action={logOut}>
        <button type="submit" className="link">
          Log out
        </button>
      </form>
    </>
  );
}

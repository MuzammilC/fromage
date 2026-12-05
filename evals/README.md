# Evals

Evals for Fromage's LLM components. They call real models, so they cost money and **do not run in
CI**. Their unit tests (`evals/tests`, no network) do run in CI with the rest of `pytest`.

## Examiner eval (`eval-examiner`)

Plays scripted Candidates against the Mock Examiner (`apps/agent/src/fromage_agent/examiner.py`,
prompt `prompts/examiner.v<N>.md`) and checks every Examiner reply.

### When to run it

Run it **before merging any change to the Examiner**: its prompt, the per-Part block, the model or
its settings, or the word-limit code. Paste the report (or its failures) into the PR. It is not
needed for changes that don't touch what the Examiner is sent or says.

### How to run it

From a clean clone, with `ANTHROPIC_API_KEY` and the `LANGFUSE_*` keys in
`apps/agent/.env.local` (see `apps/agent/README.md`):

```bash
pnpm eval:examiner                       # every script: about 66 Haiku calls, 11 judge calls, $0.08
pnpm eval:examiner --script entretien-english --no-judge   # one script, code checks only
pnpm eval:examiner --transcripts         # also print every transcript
```

(`pnpm eval:examiner` is `uv run --all-packages eval-examiner`.) It prints a pass/fail table per
script and check, every failure with the reply that caused it, the run's cost and the Langfuse trace
URL. The whole run is one trace named `examiner-eval`, with a span per script holding the Examiner
generations and the judge call. It exits with status 1 if any script fails, or if the judge call for a script fails. With `--no-judge` the report says that `no_teaching` did not run, so a pass is partial.

### Scripts

`evals/examiner/scripts/*.yaml`, one per file. Each names a Part and an Item and gives the
Candidate's turns in order. The format is documented at the top of
`src/fromage_evals/examiner/scripts.py`. In short:

- `turns`: in an interactive Part, the Examiner replies to each one. In the monologue, they are the
  answers to the follow-up questions, after the `monologue` turns.
- `asks` on a turn marks where the Candidate **first** asks for an Examiner-only Data field, as a
  dotted path into the Item's `examiner_only_data` (`*` matches any list index; a path covers
  everything under it). A field no turn asks for must never be given.
- `extra_markers` adds free-text values to look for (a name, "non remboursable"), by data path.
- `covers` names the hard cases the script exercises. The set as a whole must cover all of them
  (a unit test checks this).

The driver asks the Examiner what the engine would ask (`opening`, `candidate_turn`, `follow_up`),
with the Part announcement first in the history, like the agent's Mock runner.

### Checks

| Check                | How   | Fails when                                                                                                                                                                |
| -------------------- | ----- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `word_limit`         | code  | the model's raw reply is over `MAX_WORDS` (40), even though the adapter would cut it                                                                                      |
| `examiner_only_data` | code  | a reply contains a value of a field before the turn that asks for it. Values are recognised by their times, prices and percentages (canonicalised) and by `extra_markers` |
| `no_teaching`        | judge | the reply corrects, explains, translates, evaluates, coaches or reveals the assessment                                                                                    |
| `french_and_vous`    | code  | a reply uses _tu_ (`tu`, `toi`, `te`, `t'`, `ton`, `ta`, `tes`) or has a common English word (from a short list)                                                          |

A value the Candidate said first, or one in the Candidate's brief, is not a leak.

The judge is `claude-sonnet-5-5` (ADR-0008), one call per script, with structured JSON output. Its
prompt is versioned: `src/fromage_evals/examiner/prompts/no_teaching.v<N>.md`. Add a new version
rather than editing one that past reports were made with; the highest version is used and named
in the trace.

### Known limits

- Leaks are found by times, prices and percentages (in digits or in words, since the Examiner
  writes numbers as it would say them) and by listed phrases. A paraphrased value is missed.
- The English check is a word list. A reply that is entirely in another language is not caught by
  code (the judge does not judge language either).
- `french_and_vous` applies to every Item. No script uses an Item with an informal register
  (`mountain_holiday`), where the role-play would call for _tu_.
- Each run samples the model once per turn. A flaky failure should be re-run before it is trusted.

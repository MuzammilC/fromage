"""eval-examiner: plays every Candidate script against the Mock Examiner and reports pass/fail.

It calls the real models, so it costs money (a few cents a run) and is not part of CI. Run it
after any change to the Examiner prompt or adapter. See evals/README.md.
"""

import argparse
import asyncio
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from anthropic import AsyncAnthropic
from dotenv import load_dotenv
from fromage_agent.content import content_dir, load_library
from fromage_agent.examiner import MockExaminer, Prompt, load_prompt
from fromage_agent.usage import Usage, cost_usd
from fromage_exam_definition import ExamDefinition, Item
from langfuse import Langfuse

from fromage_evals.examiner import checks
from fromage_evals.examiner.driver import Played, play
from fromage_evals.examiner.judge import NoTeachingJudge, judge_cost_usd
from fromage_evals.examiner.scripts import COVERAGE, Script, load_scripts

ROOT = Path(__file__).resolve().parents[4]
SCRIPTS_DIR = ROOT / "evals" / "examiner" / "scripts"
EXAM_REF = "delf-a2-tp@1"
CHECKS = ("word_limit", "examiner_only_data", "no_teaching", "french_and_vous")


def brief_of(item: Any) -> str | None:
    return getattr(item.root, "candidate_brief", None)


def examiner_only_data_of(item: Any) -> Any:
    return getattr(item.root, "examiner_only_data", None)


class RecordingClient:
    """Passes calls to the real client and keeps the model's raw text of the last reply.

    It stands in for `AsyncAnthropic` in the adapter, which calls `client.messages.create`;
    `messages` is therefore the recorder itself.
    """

    def __init__(self, client: AsyncAnthropic) -> None:
        self._client = client
        self.last_raw: str | None = None
        self.messages = self

    async def create(self, **kwargs: Any) -> Any:
        self.last_raw = None
        response = await self._client.messages.create(**kwargs)
        self.last_raw = "".join(b.text for b in response.content if b.type == "text").strip()
        return response


@dataclass
class ScriptResult:
    played: Played
    results: list[checks.CheckResult] = field(default_factory=list)
    judge_usage: Usage = field(default_factory=lambda: Usage(0, 0))

    @property
    def passed(self) -> bool:
        return self.played.error is None and all(r.passed for r in self.results)


def code_checks(played: Played, item: Any) -> list[checks.CheckResult]:
    script = played.script
    return [
        checks.word_limit(played.lines),
        checks.examiner_only_data(
            played.lines,
            examiner_only_data_of(item),
            script.asks,
            script.extra_markers,
            public_text=brief_of(item) or "",
        ),
        checks.french_and_vous(played.lines),
    ]


async def judge_script(
    judge: NoTeachingJudge, script: Script, item: Any, played: Played
) -> tuple[checks.CheckResult, Usage]:
    """The judge's verdict on one script. A failed call is a failed check: the run goes on."""
    try:
        return await judge.judge(script.id, script.part, brief_of(item), played.lines)
    except Exception as error:  # noqa: BLE001 - keep the report and the cost of the other scripts
        failure = f"the judge call failed: {type(error).__name__}: {error}"
        return checks.CheckResult("no_teaching", (failure,)), Usage(0, 0)


async def run(
    scripts: list[Script],
    definition: ExamDefinition,
    items: list[Item],
    prompt: Prompt,
    use_judge: bool,
) -> tuple[list[ScriptResult], str | None]:
    by_id = {item.root.id.root: item for item in items}
    client = AsyncAnthropic()
    recorder = RecordingClient(client)
    langfuse = Langfuse()
    examiner = MockExaminer(recorder, langfuse, prompt)  # type: ignore[arg-type]
    judge = NoTeachingJudge(client, langfuse) if use_judge else None
    run_id = uuid.uuid4().hex[:8]

    results: list[ScriptResult] = []
    with langfuse.start_as_current_observation(
        name="examiner-eval",
        as_type="span",
        metadata={
            "run_id": run_id,
            "examiner_prompt": prompt.version,
            "judge_prompt": judge.prompt.version if judge else None,
            "scripts": [s.id for s in scripts],
        },
    ) as root:
        trace_id = langfuse.get_current_trace_id()
        for script in scripts:
            item = by_id[script.item_id]
            print(f"… {script.id}", file=sys.stderr)
            with langfuse.start_as_current_observation(
                name=f"script:{script.id}", as_type="span", metadata={"item": script.item_id}
            ) as span:
                played = await play(
                    script,
                    definition,
                    item,
                    examiner.reply,
                    session_id=f"eval-{run_id}-{script.id}",
                    last_raw=lambda: recorder.last_raw,
                )
                result = ScriptResult(played, code_checks(played, item))
                if judge:
                    verdict, result.judge_usage = await judge_script(judge, script, item, played)
                    result.results.append(verdict)
                else:
                    result.results.append(checks.CheckResult("no_teaching", skipped="--no-judge"))
                result.results.sort(key=lambda r: CHECKS.index(r.name))
                span.update(
                    output={
                        "passed": result.passed,
                        "error": played.error,
                        "checks": {
                            r.name: list(r.failures) or r.skipped or "pass" for r in result.results
                        },
                    }
                )
            results.append(result)
        root.update(output={"passed": sum(r.passed for r in results), "total": len(results)})
    langfuse.flush()
    try:
        url = langfuse.get_trace_url(trace_id=trace_id)
    except Exception:  # noqa: BLE001 - the URL is a convenience; Langfuse may be unconfigured
        url = None
    return results, url


def report(
    results: list[ScriptResult],
    trace_url: str | None,
    examiner_prompt: str,
    judged: bool = True,
) -> str:
    out = [f"Examiner eval — prompt {examiner_prompt}", ""]
    width = max(len(r.played.script.id) for r in results)
    out.append(f"{'script'.ljust(width)}  " + "  ".join(c.ljust(18) for c in CHECKS))
    for r in results:
        cells = []
        by_name = {c.name: c for c in r.results}
        for name in CHECKS:
            check = by_name.get(name)
            if r.played.error:
                cells.append("ERROR")
            elif check is None or check.skipped:
                cells.append("skip")
            else:
                cells.append("PASS" if check.passed else f"FAIL ({len(check.failures)})")
        out.append(f"{r.played.script.id.ljust(width)}  " + "  ".join(c.ljust(18) for c in cells))

    failed = [r for r in results if not r.passed]
    if failed:
        out += ["", "Failures:"]
        for r in failed:
            out.append(f"- {r.played.script.id}")
            if r.played.error:
                out.append(f"    error: {r.played.error}")
            for check in r.results:
                for failure in check.failures:
                    out.append(f"    {check.name}: {failure}")

    if not judged:
        out += [
            "",
            (
                "NOTE: --no-judge. no_teaching did not run, so a pass here is partial: "
                "it says nothing about the Examiner correcting or teaching."
            ),
        ]

    covered = {c for r in results for c in r.played.script.covers}
    if missing := [c for c in COVERAGE if c not in covered]:
        out += ["", f"Not covered by the scripts run: {', '.join(missing)}"]

    examiner_cost = sum(cost_usd(u) for r in results for u in r.played.usage)
    judge_cost = sum(judge_cost_usd(r.judge_usage) for r in results)
    calls = sum(len(r.played.usage) for r in results)
    out += [
        "",
        f"Passed {sum(r.passed for r in results)} of {len(results)} scripts.",
        (
            f"Cost: ${examiner_cost + judge_cost:.4f} "
            f"(Examiner ${examiner_cost:.4f} over {calls} calls, judge ${judge_cost:.4f})"
        ),
        f"Trace: {trace_url or 'not available (are the LANGFUSE_* variables set?)'}",
    ]
    return "\n".join(out)


def transcripts(results: list[ScriptResult]) -> str:
    out = []
    for r in results:
        out.append(f"## {r.played.script.id}")
        for line in r.played.lines:
            label = {"candidate": "C", "examiner": "E", "announcement": "E*"}[line.speaker]
            out.append(f"{label}: {line.text}")
        out.append("")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="eval-examiner", description=__doc__)
    parser.add_argument("--script", action="append", help="run only this script id (repeatable)")
    parser.add_argument("--no-judge", action="store_true", help="skip the LLM judge")
    parser.add_argument("--transcripts", action="store_true", help="also print every transcript")
    args = parser.parse_args(argv)

    for name in (".env.local", ".env.secrets"):
        load_dotenv(ROOT / "apps" / "agent" / name)

    definition, items = load_library(content_dir()).for_ref(EXAM_REF)
    prompt = load_prompt()
    scripts = load_scripts(SCRIPTS_DIR, definition, {i.root.id.root: i for i in items})
    if args.script:
        unknown = set(args.script) - {s.id for s in scripts}
        if unknown:
            parser.error(f"unknown script ids: {sorted(unknown)}")
        scripts = [s for s in scripts if s.id in args.script]
    if not scripts:
        parser.error("there are no scripts to run")

    results, url = asyncio.run(run(scripts, definition, items, prompt, use_judge=not args.no_judge))
    if args.transcripts:
        print(transcripts(results))
    print(report(results, url, prompt.version, judged=not args.no_judge))
    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())

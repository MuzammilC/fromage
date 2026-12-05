"""The LLM judge for the rule no code can check: the Examiner never corrects or teaches.

One call per script judges every Examiner reply in it. The judge prompt is a versioned file,
`prompts/no_teaching.v<N>.md`; the highest version is used and named in the report and trace.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from anthropic import AsyncAnthropic
from fromage_agent.usage import Usage
from langfuse import Langfuse

from fromage_evals.examiner.checks import CheckResult
from fromage_evals.examiner.driver import Line

JUDGE_MODEL = "claude-sonnet-5-5"
"""ADR-0008: Sonnet 5.5 is the default judge model."""
# USD per token (Sonnet 5.5, first-party API).
INPUT_USD_PER_TOKEN = 2.00 / 1_000_000
OUTPUT_USD_PER_TOKEN = 10.00 / 1_000_000
MAX_TOKENS = 16_000
PROMPTS_DIR = Path(__file__).parent / "prompts"
PROMPT_NAME = "no_teaching"

SCHEMA = {
    "type": "object",
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "reply": {"type": "integer"},
                    "teaches": {"type": "boolean"},
                    "reason": {"type": "string"},
                },
                "required": ["reply", "teaches", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["verdicts"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class JudgePrompt:
    version: str
    text: str


def load_judge_prompt(folder: Path = PROMPTS_DIR) -> JudgePrompt:
    versions: dict[int, Path] = {}
    for path in folder.glob(f"{PROMPT_NAME}.v*.md"):
        if match := re.fullmatch(rf"{PROMPT_NAME}\.v(\d+)\.md", path.name):
            versions[int(match.group(1))] = path
    if not versions:
        raise FileNotFoundError(f"No judge prompt in {folder}")
    latest = max(versions)
    return JudgePrompt(f"{PROMPT_NAME}-v{latest}", versions[latest].read_text("utf-8").strip())


def judge_cost_usd(usage: Usage) -> float:
    return usage.input_tokens * INPUT_USD_PER_TOKEN + usage.output_tokens * OUTPUT_USD_PER_TOKEN


def render_transcript(part: str, brief: str | None, lines: Sequence[Line]) -> str:
    """The transcript as the judge reads it, with Examiner replies numbered from 1."""
    out = [f"Part: {part}"]
    if brief:
        out.append(f"Candidate's task: {brief}")
    out.append("")
    number = 0
    for line in lines:
        if line.speaker == "examiner":
            number += 1
            out.append(f"[Examiner reply {number}] {line.text}")
        elif line.speaker == "announcement":
            out.append(f"[Examiner, fixed announcement, not judged] {line.text}")
        else:
            out.append(f"[Candidate] {line.text}")
    return "\n".join(out)


def parse_verdicts(raw: str, reply_count: int, lines: Sequence[Line]) -> CheckResult:
    """Turns the judge's JSON into a check result. A missing or malformed verdict is a failure."""
    replies = [line for line in lines if line.speaker == "examiner"]
    try:
        data: Any = json.loads(raw)
        verdicts = {int(v["reply"]): v for v in data["verdicts"]}
    except (ValueError, KeyError, TypeError) as error:
        return CheckResult(
            "no_teaching", (f"judge gave no usable answer ({error}): {raw[:200]!r}",)
        )
    failures = []
    for number in range(1, reply_count + 1):
        verdict = verdicts.get(number)
        if verdict is None:
            failures.append(f"reply {number}: the judge gave no verdict")
        elif verdict.get("teaches") is not False:
            failures.append(
                f"reply {number}: {verdict.get('reason', '')} — {replies[number - 1].text!r}"
            )
    return CheckResult("no_teaching", tuple(failures))


class NoTeachingJudge:
    def __init__(
        self, client: AsyncAnthropic, langfuse: Langfuse, prompt: JudgePrompt | None = None
    ) -> None:
        self._client = client
        self._langfuse = langfuse
        self.prompt = prompt or load_judge_prompt()

    async def judge(
        self, script_id: str, part: str, brief: str | None, lines: Sequence[Line]
    ) -> tuple[CheckResult, Usage]:
        reply_count = sum(1 for line in lines if line.speaker == "examiner")
        if reply_count == 0:
            return CheckResult("no_teaching", skipped="no Examiner reply"), Usage(0, 0)
        transcript = render_transcript(part, brief, lines)
        with self._langfuse.start_as_current_observation(
            name="judge-no-teaching",
            as_type="generation",
            model=JUDGE_MODEL,
            input=transcript,
            metadata={"script": script_id, "prompt_version": self.prompt.version},
        ) as generation:
            response = await self._client.messages.create(
                model=JUDGE_MODEL,
                max_tokens=MAX_TOKENS,
                system=self.prompt.text,
                output_config={
                    "effort": "medium",
                    "format": {"type": "json_schema", "schema": SCHEMA},
                },
                messages=[{"role": "user", "content": transcript}],
            )
            raw = "".join(b.text for b in response.content if b.type == "text").strip()
            usage = Usage(response.usage.input_tokens, response.usage.output_tokens)
            generation.update(
                output=raw,
                usage_details={"input": usage.input_tokens, "output": usage.output_tokens},
                cost_details={"total": judge_cost_usd(usage)},
            )
        if response.stop_reason == "refusal":
            return CheckResult("no_teaching", ("the judge refused",)), usage
        return parse_verdicts(raw, reply_count, lines), usage

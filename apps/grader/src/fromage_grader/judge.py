"""The Judge: one structured model call that rates one Criterion of a Session (ADR-0004).

The Judge returns a Band, Evidence quotes and what is missing. It never returns points: code
sums those from the Grid. The prompt is a versioned file, `prompts/judge.v<N>.md`; the highest
version is used and named in every trace and Judgement.

`Model` is the seam. `AnthropicModel` is the real adapter; tests use a fake.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from fromage_exam_definition.generated import Criterion

from fromage_grader.evidence import TranscriptTurn

JUDGE_MODEL = "claude-sonnet-5-5"
"""ADR-0008: Sonnet 5.5 is the default judge model."""
# USD per token (Sonnet 5.5, first-party API).
INPUT_USD_PER_TOKEN = 2.00 / 1_000_000
OUTPUT_USD_PER_TOKEN = 10.00 / 1_000_000
# Room for the model's own reasoning as well as the short JSON answer.
MAX_TOKENS = 16_000
PROMPTS_DIR = Path(__file__).parent / "prompts"
PROMPT_NAME = "judge"

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "band": {"type": "integer"},
        "evidence": {"type": "array", "items": {"type": "string"}},
        "missing": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["band", "evidence", "missing"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Prompt:
    version: str
    text: str


def load_prompt(folder: Path = PROMPTS_DIR, name: str = PROMPT_NAME) -> Prompt:
    """The highest `<name>.v<N>.md` in `folder`, named `<name>-v<N>` in traces."""
    versions: dict[int, Path] = {}
    for path in folder.glob(f"{name}.v*.md"):
        match = re.fullmatch(rf"{re.escape(name)}\.v(\d+)\.md", path.name)
        if match:
            versions[int(match.group(1))] = path
    if not versions:
        raise FileNotFoundError(f"No prompt named {name} in {folder}")
    latest = max(versions)
    return Prompt(f"{name}-v{latest}", versions[latest].read_text(encoding="utf-8").strip())


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int


def cost_usd(usage: Usage) -> float:
    return usage.input_tokens * INPUT_USD_PER_TOKEN + usage.output_tokens * OUTPUT_USD_PER_TOKEN


@dataclass(frozen=True)
class ModelRequest:
    system: str
    user: str
    schema: dict[str, Any]
    # Shown on the trace: the Criterion, the sample number, the prompt version.
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ModelReply:
    text: str
    usage: Usage
    refused: bool = False


class Model(Protocol):
    def complete(self, request: ModelRequest) -> ModelReply:
        """One call. Raises if the call itself fails."""


class JudgeError(RuntimeError):
    """The Judge could not rate a Criterion. Tokens already spent still cost money."""

    def __init__(self, message: str, cost_usd: float = 0.0) -> None:
        super().__init__(message)
        self.cost_usd = cost_usd


class JudgementParseError(ValueError):
    """The Judge's answer is not the JSON shape the prompt asks for."""


@dataclass(frozen=True)
class RawJudgement:
    """What the Judge said, before the Evidence is checked."""

    band: int
    quotes: list[str]
    missing: list[str]


def _string_list(data: dict[str, Any], key: str) -> list[str]:
    value = data.get(key)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise JudgementParseError(f"{key!r} must be a list of strings")
    return list(value)


def parse_judgement(raw: str) -> RawJudgement:
    try:
        data = json.loads(raw)
    except ValueError as error:
        raise JudgementParseError(f"not JSON: {error}") from error
    if not isinstance(data, dict):
        raise JudgementParseError("expected a JSON object")
    band = data.get("band")
    # bool is an int in Python, so `true` would otherwise pass as Band 1.
    if not isinstance(band, int) or isinstance(band, bool) or not 0 <= band <= 3:
        raise JudgementParseError(f"'band' must be an integer from 0 to 3, got {band!r}")
    return RawJudgement(band, _string_list(data, "evidence"), _string_list(data, "missing"))


def render_user_message(
    criterion: Criterion, level: str, transcript: Sequence[TranscriptTurn]
) -> str:
    """The Criterion, what each Band looks like and the whole Transcript. No points."""
    lines = [f"Criterion: {criterion.key}", f"Target Level: {level}"]
    if criterion.descriptors:
        d = criterion.descriptors
        lines += [
            "",
            "What each Band looks like for this Criterion:",
            f"- Band 1: {d.band_1}",
            f"- Band 2: {d.band_2}",
            f"- Band 3: {d.band_3}",
        ]
    lines += ["", "Transcript:"]
    for turn in transcript:
        speaker = "Candidate" if turn.speaker == "candidate" else "Examiner"
        lines.append(f"[{turn.seq}] {speaker}: {turn.text}")
    return "\n".join(lines)


class AnthropicModel:
    """The real Judge model on Claude, with each call traced in Langfuse as a generation."""

    def __init__(self, client: Any, langfuse: Any, model: str = JUDGE_MODEL) -> None:
        self._client = client
        self._langfuse = langfuse
        self._model = model

    def complete(self, request: ModelRequest) -> ModelReply:
        with self._langfuse.start_as_current_observation(
            name="judge",
            as_type="generation",
            model=self._model,
            input=request.user,
            metadata=request.metadata,
        ) as generation:
            response = self._client.messages.create(
                model=self._model,
                max_tokens=MAX_TOKENS,
                system=request.system,
                output_config={
                    "effort": "medium",
                    "format": {"type": "json_schema", "schema": request.schema},
                },
                messages=[{"role": "user", "content": request.user}],
            )
            text = "".join(b.text for b in response.content if b.type == "text").strip()
            usage = Usage(response.usage.input_tokens, response.usage.output_tokens)
            generation.update(
                output=text,
                usage_details={"input": usage.input_tokens, "output": usage.output_tokens},
                cost_details={"total": cost_usd(usage)},
            )
        return ModelReply(text, usage, refused=response.stop_reason == "refusal")

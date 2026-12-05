"""The Mock Examiner's LLM adapter on Claude Haiku, with a cached prompt prefix.

The adapter takes the context the engine gives it (an `AskExaminer`) and the Part's turns so
far. It decides nothing about Parts or timing.

Prompt layout, in order:
1. A stable prefix (persona and Mock rules): the same for every Part and Session, marked for
   prompt caching.
2. A per-Part block: the Part, the Item, the Examiner role and the Examiner-only Data of this
   Part's Item only.
3. The Part's turns so far, then the last Candidate message or a short bracketed instruction.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from anthropic import AsyncAnthropic
from langfuse import Langfuse

from fromage_agent.usage import MODEL, ExaminerError, Usage, cost_usd

PROMPTS_DIR = Path(__file__).parent / "prompts"
PROMPT_NAME = "examiner"
MAX_WORDS = 40
"""A reply is at most this many words. The prompt says so too; the code enforces it."""
MAX_SENTENCES = 2
MAX_TOKENS = 512
CACHE = {"type": "ephemeral"}


@dataclass(frozen=True)
class Prompt:
    version: str
    text: str


def load_prompt(folder: Path = PROMPTS_DIR, name: str = PROMPT_NAME) -> Prompt:
    """The highest `<name>.v<N>.md` in `folder`, named `<name>-v<N>` in traces.

    The Examiner prompt is `examiner.v<N>.md`; the evals load their own versioned prompts the same way.
    """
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
class Turn:
    speaker: Literal["candidate", "examiner"]
    text: str


@dataclass(frozen=True)
class ExaminerReply:
    text: str
    usage: Usage


class ExaminerItemView(Protocol):
    """The fields of the engine's `ExaminerItem` this adapter reads."""

    type: str
    questions: tuple[str, ...]
    candidate_brief: str | None
    suggested_angles: tuple[str, ...]
    examiner_role: str | None
    examiner_only_data: dict[str, Any] | None
    expected_speech_acts: tuple[str, ...]
    register: str | None


class AskView(Protocol):
    """The fields of the engine's `AskExaminer` this adapter reads."""

    part: str
    reason: str
    item: Any
    candidate_text: str | None
    follow_up_number: int | None


_INSTRUCTIONS = {
    "opening": "[Ouvre cette partie : pose ta première question au candidat.]",
    "next_question": "[Le candidat n'a pas répondu. Pose la question suivante.]",
    "reformulate": (
        "[Le candidat n'a pas répondu. Reformule ta dernière question avec des mots plus "
        "simples, sans changer le sens.]"
    ),
    "follow_up": (
        "[Le candidat a fini son monologue. Pose une seule question complémentaire sur le sujet.]"
    ),
}
_START = "[L'épreuve commence.]"


def enforce_word_limit(text: str, max_words: int = MAX_WORDS) -> str:
    """Keep whole sentences, at most two and at most `max_words` words in all.

    If even the first sentence is too long, cut it at the word limit.
    """
    sentences = re.findall(r"[^.!?…]+[.!?…]*", text.strip())
    kept: list[str] = []
    words = 0
    for sentence in sentences[:MAX_SENTENCES]:
        count = len(sentence.split())
        if words + count > max_words:
            break
        kept.append(sentence.strip())
        words += count
    if kept:
        return " ".join(kept)
    return " ".join(text.split()[:max_words]).rstrip(",;:") + "."


def part_block(ask: AskView) -> str:
    """What the Examiner knows about this Part only. Examiner-only Data goes here and nowhere else."""
    lines = [f"## Partie en cours : {ask.part}"]
    item = ask.item
    if item is not None:
        lines.append(f"Type de sujet : {item.type}")
        if item.candidate_brief:
            lines.append(f"Consigne donnée au candidat : {item.candidate_brief}")
        if item.examiner_role:
            lines.append(f"Ton rôle : {item.examiner_role}")
        if item.register:
            lines.append(f"Registre : {item.register}")
        if item.questions:
            lines.append("Questions possibles :\n" + "\n".join(f"- {q}" for q in item.questions))
        if item.suggested_angles:
            lines.append(
                "Pistes données au candidat :\n"
                + "\n".join(f"- {a}" for a in item.suggested_angles)
            )
        if item.expected_speech_acts:
            lines.append("Actes de parole attendus : " + ", ".join(item.expected_speech_acts))
        if item.examiner_only_data:
            data = json.dumps(item.examiner_only_data, ensure_ascii=False, sort_keys=True, indent=2)
            lines.append(
                "Données de l'examinateur (à donner seulement si le candidat les demande) :\n"
                + data
            )
    if ask.follow_up_number:
        lines.append(f"Question complémentaire numéro {ask.follow_up_number}.")
    return "\n".join(lines)


def build_messages(ask: AskView, history: list[Turn]) -> list[dict[str, str]]:
    messages = [
        {"role": "user" if t.speaker == "candidate" else "assistant", "content": t.text}
        for t in history
    ]
    if not messages or messages[0]["role"] != "user":
        messages.insert(0, {"role": "user", "content": _START})
    if ask.reason == "candidate_turn":
        messages.append({"role": "user", "content": ask.candidate_text or ""})
    else:
        messages.append({"role": "user", "content": _INSTRUCTIONS[ask.reason]})
    return messages


class MockExaminer:
    def __init__(
        self, client: AsyncAnthropic, langfuse: Langfuse, prompt: Prompt | None = None
    ) -> None:
        self._client = client
        self._langfuse = langfuse
        self._prompt = prompt or load_prompt()

    async def reply(self, session_id: str, ask: AskView, history: list[Turn]) -> ExaminerReply:
        """Ask the model for the Examiner's next line. `history` is this Part's turns so far."""
        system = [
            {"type": "text", "text": self._prompt.text, "cache_control": CACHE},
            # Cached too, so later calls in the same Part also read it from cache.
            {"type": "text", "text": part_block(ask), "cache_control": CACHE},
        ]
        messages = build_messages(ask, history)
        with self._langfuse.start_as_current_observation(
            name=f"examiner-{ask.reason}",
            as_type="generation",
            model=MODEL,
            input={"part": ask.part, "messages": messages},
            metadata={
                "session_id": session_id,
                "prompt_version": self._prompt.version,
                "part": ask.part,
                "reason": ask.reason,
            },
        ) as generation:
            response = await self._client.messages.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                system=system,
                output_config={"effort": "low"},
                messages=messages,
            )
            raw = "".join(b.text for b in response.content if b.type == "text").strip()
            usage = _usage(response.usage)
            reply = enforce_word_limit(raw) if raw else ""
            generation.update(
                output=reply,
                usage_details={
                    "input": usage.input_tokens,
                    "output": usage.output_tokens,
                    "cache_read_input": usage.cache_read_tokens,
                    "cache_creation_input": usage.cache_write_tokens,
                },
                cost_details={"total": cost_usd(usage)},
            )
        if not reply:
            raise ExaminerError(f"Empty reply (stop_reason={response.stop_reason})", usage)
        return ExaminerReply(text=reply, usage=usage)


def _usage(raw: Any) -> Usage:
    return Usage(
        input_tokens=raw.input_tokens,
        output_tokens=raw.output_tokens,
        cache_write_tokens=getattr(raw, "cache_creation_input_tokens", None) or 0,
        cache_read_tokens=getattr(raw, "cache_read_input_tokens", None) or 0,
    )

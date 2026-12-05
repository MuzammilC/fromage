"""Plays a Candidate script against the Mock Examiner, asking it what the engine would ask.

It mirrors the agent's Mock runner for one Part: the history starts with the Part
announcement; an interactive Part opens with an `opening` ask and then answers every Candidate
turn; a listen-only Part takes the monologue in silence, then asks follow-ups, one before each
Candidate answer and one more after it, up to the engine's limit.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from fromage_agent.examiner import AskView, ExaminerReply, Turn
from fromage_agent.usage import ExaminerError, Usage
from fromage_exam_definition import ExamDefinition, Item
from fromage_exam_engine import AskExaminer, EngineConfig, examiner_item
from fromage_exam_engine.lines import part_announcement

from fromage_evals.examiner.scripts import Script

ReplyFn = Callable[[str, AskView, list[Turn]], Awaitable[ExaminerReply]]


@dataclass(frozen=True)
class Line:
    speaker: str
    """`candidate`, `examiner` (an LLM reply) or `announcement` (a fixed line)."""
    text: str
    after_turn: int
    """How many Candidate turns came before this line, this one included for the Candidate."""
    reason: str | None = None
    """For an Examiner reply: why it was asked (`opening`, `candidate_turn`, `follow_up`)."""
    raw: str | None = None
    """For an Examiner reply: the model's text before the adapter's word-limit cut."""


@dataclass
class Played:
    script: Script
    lines: list[Line] = field(default_factory=list)
    usage: list[Usage] = field(default_factory=list)
    error: str | None = None

    @property
    def replies(self) -> list[Line]:
        return [line for line in self.lines if line.speaker == "examiner"]


async def play(
    script: Script,
    definition: ExamDefinition,
    item: Item,
    reply: ReplyFn,
    session_id: str,
    last_raw: Callable[[], str | None] = lambda: None,
) -> Played:
    """`last_raw` returns the model's raw text for the latest call, when the caller records it."""
    part = next(p for p in definition.parts if p.key == script.part)
    view = examiner_item(item)
    played = Played(script)
    history: list[Turn] = []
    turn = 0

    def add(speaker: str, text: str, **extra: Any) -> None:
        played.lines.append(Line(speaker, text, turn, **extra))
        if speaker != "candidate":
            history.append(Turn("examiner", text))
        else:
            history.append(Turn("candidate", text))

    async def ask(reason: str, candidate_text: str | None = None, follow_up: int | None = None):
        request = AskExaminer(
            part=part.key,
            reason=reason,
            item=view,
            candidate_text=candidate_text,
            may_wrap_up=False,
            follow_up_number=follow_up,
        )
        answer = await reply(session_id, request, list(history))
        played.usage.append(answer.usage)
        if candidate_text is not None:
            add("candidate", candidate_text)
        add("examiner", answer.text, reason=reason, raw=last_raw())

    add("announcement", part_announcement(part))
    try:
        if part.turn_mode.value == "listen_only":
            for line in script.monologue:
                turn = line.number
                add("candidate", line.text)
            max_follow_ups = EngineConfig().max_follow_ups
            asked = 1
            await ask("follow_up", follow_up=asked)
            for line in script.turns:
                turn = line.number
                add("candidate", line.text)
                if asked >= max_follow_ups:
                    break
                asked += 1
                await ask("follow_up", follow_up=asked)
        else:
            await ask("opening")
            for line in script.turns:
                turn = line.number
                await ask("candidate_turn", candidate_text=line.text)
    except ExaminerError as error:
        played.usage.append(error.usage)
        played.error = f"Examiner call failed: {error}"
    except Exception as error:  # noqa: BLE001 - one broken script must not stop the run
        played.error = f"Examiner call failed: {type(error).__name__}: {error}"
    return played

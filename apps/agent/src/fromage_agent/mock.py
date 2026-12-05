"""Runs a text Mock: feeds the exam engine room events and carries out what it asks for.

One `MockRunner` per Session (ADR-0003). The engine decides; the runner only does I/O. Every
dependency is injected (room, Examiner, store, clock), so a whole Mock is tested with fakes.

Room protocol:
- topic `chat`: plain text, one Examiner line or Candidate turn per stream.
- topic `mock`: JSON `RoomMessage`s (`schema/room-protocol.schema.json`).

Nothing the runner sends carries Examiner-only Data: the only effect with it is `AskExaminer`,
which goes to the Examiner, never to the room. A Draw card is the Item's Candidate brief.
"""

import asyncio
import logging
import re
from collections.abc import Awaitable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol, TypeVar

from fromage_exam_definition import Item
from fromage_exam_engine import (
    AskExaminer,
    CandidateActivity,
    CandidateDone,
    CandidateTurn,
    ChoseItem,
    Effect,
    Event,
    ExamEngine,
    ExaminerDone,
    Phase,
    PhaseChanged,
    QuestionUnanswered,
    Ready,
    RepeatQuestion,
    SayFixedLine,
    SessionEnded,
    ShowDraw,
    SimplifyQuestion,
    Tick,
    WrapUpAllowed,
)
from fromage_exam_engine import lines as fixed_lines

from fromage_agent.examiner import ExaminerReply, Turn
from fromage_agent.protocol_generated import (
    ChooseItem,
    Done,
    Draw,
    DrawCard,
    ExaminerTyping,
    RoomMessage,
    State,
)
from fromage_agent.protocol_generated import Ready as ReadyMessage
from fromage_agent.protocol_generated import Typing as TypingMessage
from fromage_agent.store import SessionEnd, TurnKind
from fromage_agent.usage import ExaminerError, Usage, cost_usd

logger = logging.getLogger(__name__)

ERROR_LINE = "Désolé, une erreur est survenue. Veuillez patienter un instant."
T = TypeVar("T")


@dataclass(frozen=True)
class CandidateText:
    """The Candidate sent a turn on topic `chat`."""

    text: str


@dataclass(frozen=True)
class CandidateLeft:
    """The Candidate left the room."""


Inbox = CandidateText | CandidateLeft | RoomMessage


class Clock(Protocol):
    def now(self) -> float:
        """Seconds since the Unix epoch."""
        ...

    def wall(self) -> datetime: ...

    async def wait_for(self, awaitable: Awaitable[T], timeout: float | None) -> T:
        """Wait for `awaitable`, raising `TimeoutError` after `timeout` seconds (None: forever)."""
        ...


class Room(Protocol):
    async def send_chat(self, text: str) -> None: ...

    async def send_message(self, message: RoomMessage) -> None: ...


class Examiner(Protocol):
    async def reply(
        self, session_id: str, ask: AskExaminer, history: list[Turn]
    ) -> ExaminerReply: ...


class Store(Protocol):
    async def next_seq(self, session_id: str) -> int: ...

    async def add_turn(
        self,
        session_id: str,
        seq: int,
        speaker: str,
        text: str,
        started_at: datetime,
        ended_at: datetime | None,
        part_key: str | None,
        kind: TurnKind,
    ) -> None: ...

    async def add_draws(
        self, session_id: str, part_key: str, items: list[tuple[str, int]]
    ) -> None: ...

    async def choose_item(self, session_id: str, part_key: str, item_id: str) -> None: ...

    async def add_cost(self, session_id: str, usd: float, breakdown: dict[str, float]) -> None: ...

    async def finish_session(self, session_id: str, status: SessionEnd) -> None: ...


class SystemClock:
    def now(self) -> float:
        return datetime.now(UTC).timestamp()

    def wall(self) -> datetime:
        return datetime.now(UTC)

    async def wait_for(self, awaitable: Awaitable[T], timeout: float | None) -> T:
        return await asyncio.wait_for(awaitable, timeout)


def shorter(question: str) -> str:
    """The last sentence of a question: the same ask, in fewer words."""
    sentences = [s.strip() for s in re.findall(r"[^.!?…]+[.!?…]*", question) if s.strip()]
    return sentences[-1] if sentences else question


class MockRunner:
    def __init__(
        self,
        session_id: str,
        engine: ExamEngine,
        examiner: Examiner,
        store: Store,
        room: Room,
        clock: Clock,
        items: list[Item],
    ) -> None:
        self._session_id = session_id
        self._engine = engine
        self._examiner = examiner
        self._store = store
        self._room = room
        self._clock = clock
        self._versions = {i.root.id.root: i.root.version for i in items}

        self._seq = 0
        self._last_at = 0.0
        self._ended = False
        self._phase = Phase.DRAW
        self._part: str | None = None
        self._phase_started_at = 0.0
        self._deadline: float | None = None
        self._draws: list[Draw] = []
        self._part_turns: list[Turn] = []
        self._last_question: str | None = None
        self._state_dirty = False

    @property
    def ended(self) -> bool:
        return self._ended

    # --- the loop ---

    async def run(self, inbox: "asyncio.Queue[Inbox]") -> None:
        """Play the Mock until it ends or the Candidate leaves. Sleeps until the next deadline."""
        await self.start()
        while not self._ended:
            deadline = self._engine.next_deadline
            timeout = None if deadline is None else max(0.0, deadline - self._clock.now())
            try:
                item = await self._clock.wait_for(inbox.get(), timeout)
            except TimeoutError:
                await self.wake()
                continue
            match item:
                case CandidateLeft():
                    await self.abandon()
                case CandidateText(text=text):
                    await self.on_chat(text)
                case RoomMessage():
                    await self.handle(item)

    async def start(self) -> None:
        self._seq = await self._store.next_seq(self._session_id)
        await self._perform(self._engine.start(self._at()))

    async def wake(self) -> None:
        """Send the engine a Tick, if a deadline has been reached."""
        deadline = self._engine.next_deadline
        if self._ended or deadline is None or deadline > self._clock.now():
            return
        await self._feed(Tick(self._at()))

    async def abandon(self) -> None:
        """The Candidate left. A Session that already completed stays completed."""
        if self._ended:
            return
        self._ended = True
        await self._finish("abandoned")

    # --- what the Candidate sends ---

    async def on_chat(self, text: str) -> None:
        text = text.strip()
        if self._ended or not text:
            return
        at = self._at()
        await self._save_turn("candidate", text, "reply", self._part)
        if self._part is not None:
            self._part_turns.append(Turn("candidate", text))
        await self._feed(CandidateTurn(at, text))

    async def handle(self, message: RoomMessage) -> None:
        if self._ended:
            return
        at = self._at()
        match message.root:
            case ChooseItem(part=part, item_id=item_id):
                await self._choose(part.root, item_id, at)
            case ReadyMessage():
                await self._feed(Ready(at))
            case TypingMessage():
                await self._feed(CandidateActivity(at))
            case Done():
                await self._feed(CandidateDone(at))
            case _:
                logger.warning("Ignoring %s from the Candidate", type(message.root).__name__)

    async def _choose(self, part: str, item_id: str, at: float) -> None:
        offered = self._engine.draws.get(part)
        if self._engine.phase is not Phase.DRAW or offered is None or item_id not in offered:
            logger.warning(
                "Ignoring choice %s for %s in Session %s", item_id, part, self._session_id
            )
            return
        if part in self._engine.chosen:
            return  # the first choice stands
        await self._feed(ChoseItem(at, part, item_id))
        await self._guard(self._store.choose_item(self._session_id, part, item_id), "choice")
        self._state_dirty = True
        await self._flush_state()

    # --- carrying out effects ---

    def _at(self) -> float:
        self._last_at = max(self._last_at, self._clock.now())
        return self._last_at

    async def _feed(self, event: Event) -> None:
        await self._perform(self._engine.handle(event))

    async def _perform(self, effects: list[Effect]) -> None:
        for effect in effects:
            match effect:
                case PhaseChanged():
                    self._phase_changed(effect)
                case ShowDraw():
                    await self._show_draw(effect)
                case SayFixedLine(text=text):
                    kind: TurnKind = "move_on" if text == fixed_lines.MOVE_ON else "transition"
                    await self._say(text, kind)
                case AskExaminer():
                    await self._ask_examiner(effect)
                case RepeatQuestion():
                    if self._last_question:
                        await self._say(self._last_question, "relance")
                case SimplifyQuestion():
                    if self._last_question:
                        await self._say(shorter(self._last_question), "relance")
                case SessionEnded():
                    self._ended = True
                case WrapUpAllowed() | QuestionUnanswered():
                    pass  # the next Examiner call carries `may_wrap_up`; the Judge reads the Transcript
        await self._flush_state()
        if any(isinstance(e, SessionEnded) for e in effects):
            await self._finish("completed")

    def _phase_changed(self, effect: PhaseChanged) -> None:
        self._phase = effect.phase
        self._part = effect.part
        self._phase_started_at = effect.started_at
        self._deadline = effect.deadline
        self._part_turns = []
        self._state_dirty = True

    async def _show_draw(self, effect: ShowDraw) -> None:
        cards = [
            DrawCard(item_id=c.item_id, candidate_brief=c.candidate_brief) for c in effect.cards
        ]
        self._draws.append(Draw(part=effect.part, cards=cards))
        self._state_dirty = True
        offered = [(c.item_id, self._versions[c.item_id]) for c in effect.cards]
        await self._guard(self._store.add_draws(self._session_id, effect.part, offered), "draws")

    async def _say(self, text: str, kind: TurnKind) -> None:
        started = self._clock.wall()
        await self._room.send_chat(text)
        await self._save_turn("examiner", text, kind, self._part, started)
        if self._part is not None:
            self._part_turns.append(Turn("examiner", text))

    async def _ask_examiner(self, ask: AskExaminer) -> None:
        history = list(self._part_turns)
        if ask.reason == "candidate_turn" and history and history[-1].speaker == "candidate":
            history.pop()  # the examiner adapter adds the message it answers itself
        await self._room.send_message(
            RoomMessage(ExaminerTyping(type="examiner_typing", typing=True))
        )
        started = self._clock.wall()
        reply: ExaminerReply | None = None
        try:
            reply = await self._examiner.reply(self._session_id, ask, history)
        except ExaminerError as error:
            logger.exception("Examiner call failed in Session %s", self._session_id)
            await self._record_cost(error.usage)
        except Exception:
            logger.exception("Examiner call failed in Session %s", self._session_id)
        finally:
            await self._room.send_message(
                RoomMessage(ExaminerTyping(type="examiner_typing", typing=False))
            )
        if reply is None:
            await self._room.send_chat(ERROR_LINE)  # not a turn: it is not part of the exam
        else:
            await self._record_cost(reply.usage)
            await self._room.send_chat(reply.text)
            kind: TurnKind = "relance" if ask.reason == "reformulate" else "reply"
            await self._save_turn("examiner", reply.text, kind, self._part, started)
            self._part_turns.append(Turn("examiner", reply.text))
            self._last_question = reply.text
        # Silence is counted from here, whether or not the Examiner could answer.
        await self._feed(ExaminerDone(self._at()))

    # --- the room and the store ---

    async def _flush_state(self) -> None:
        if not self._state_dirty:
            return
        self._state_dirty = False
        draw_parts = {d.part.root for d in self._draws}
        state = State(
            type="state",
            phase=self._phase.value,
            part=self._part,
            started_at=_ms(self._phase_started_at),
            sent_at=_ms(self._clock.now()),
            deadline=None if self._deadline is None else _ms(self._deadline),
            draws=list(self._draws),
            chosen={p: i for p, i in self._engine.chosen.items() if p in draw_parts},
        )
        await self._guard(self._room.send_message(RoomMessage(state)), "state")

    async def _save_turn(
        self,
        speaker: str,
        text: str,
        kind: TurnKind,
        part_key: str | None,
        started: datetime | None = None,
    ) -> None:
        started = started or self._clock.wall()
        try:
            await self._store.add_turn(
                self._session_id,
                self._seq,
                speaker,
                text,
                started,
                self._clock.wall(),
                part_key,
                kind,
            )
        except Exception:
            # A lost turn is better than a Mock that stops. The seq is reused by the next turn.
            logger.exception("Could not save a turn in Session %s", self._session_id)
            return
        self._seq += 1

    async def _record_cost(self, usage: Usage) -> None:
        usd = cost_usd(usage)
        await self._guard(self._store.add_cost(self._session_id, usd, {"llm": usd}), "cost")

    async def _finish(self, status: SessionEnd) -> None:
        await self._guard(self._store.finish_session(self._session_id, status), f"status {status}")

    async def _guard(self, awaitable: Awaitable[object], what: str) -> None:
        """Bookkeeping and room updates must never stop the Mock."""
        try:
            await awaitable
        except Exception:
            logger.exception("Could not send or save %s in Session %s", what, self._session_id)


def _ms(seconds: float) -> int:
    return int(seconds * 1000)


def parse_room_message(payload: str) -> RoomMessage | None:
    """A `mock` topic payload from the Candidate's browser, or None if it is not a valid message."""
    try:
        return RoomMessage.model_validate_json(payload)
    except ValueError:
        return None

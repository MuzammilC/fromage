"""LiveKit Agents worker: runs a text Mock in a Session room (ADR-0003).

The room is `session-<sessionId>`. The Candidate's browser sends turns as text streams on topic
`chat` and control messages (JSON, `schema/room-protocol.schema.json`) on topic `mock`; the agent
answers on the same two topics. All the logic lives in `mock.py`; this module is the LiveKit,
Anthropic, Langfuse and Supabase wiring.
"""

import asyncio
import logging

from anthropic import AsyncAnthropic
from dotenv import load_dotenv
from fromage_exam_engine import EngineConfig, ExamEngine
from langfuse import Langfuse, propagate_attributes
from livekit import rtc
from livekit.agents import AutoSubscribe, JobContext, JobProcess, WorkerOptions, cli

from fromage_agent.content import UnknownExamDefinition, load_library
from fromage_agent.examiner import MockExaminer
from fromage_agent.mock import (
    CandidateLeft,
    CandidateText,
    Inbox,
    MockRunner,
    SystemClock,
    parse_room_message,
)
from fromage_agent.protocol_generated import RoomMessage
from fromage_agent.store import create_store

CHAT_TOPIC = "chat"
MOCK_TOPIC = "mock"
ROOM_PREFIX = "session-"  # must match roomNameFor in apps/web/lib/livekit/session-token.ts
logger = logging.getLogger("fromage-agent")

load_dotenv()


def session_id_from_room(room_name: str) -> str:
    if not room_name.startswith(ROOM_PREFIX):
        raise ValueError(f"Unexpected room name {room_name!r}")
    return room_name[len(ROOM_PREFIX) :]


class LiveKitRoom:
    """The `Room` the runner talks to: Examiner lines on `chat`, Mock state on `mock`."""

    def __init__(self, room: rtc.Room) -> None:
        self._room = room

    async def send_chat(self, text: str) -> None:
        await self._room.local_participant.send_text(text, topic=CHAT_TOPIC)

    async def send_message(self, message: RoomMessage) -> None:
        await self._room.local_participant.send_text(message.model_dump_json(), topic=MOCK_TOPIC)


def is_candidate(participant: rtc.RemoteParticipant) -> bool:
    return participant.kind != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT


def prewarm(proc: JobProcess) -> None:
    """Read every Exam Definition and Item once per process, so a bad file fails at start-up."""
    proc.userdata["library"] = load_library()


async def entrypoint(ctx: JobContext) -> None:
    session_id = session_id_from_room(ctx.room.name)
    library = ctx.proc.userdata.get("library") or load_library()
    store = await create_store()
    session = await store.get_session(session_id)
    if session["mode"] != "mock" or session["medium"] != "text":
        logger.error(
            "Session %s is %s/%s: only text Mocks run here",
            session_id,
            session["mode"],
            session["medium"],
        )
        return
    if session["status"] != "in_progress":
        logger.warning("Session %s is already %s", session_id, session["status"])
        return
    try:
        definition, items = library.for_ref(session["exam_definition_ref"])
    except UnknownExamDefinition:
        logger.exception("Session %s refers to an unknown Exam Definition", session_id)
        await store.finish_session(session_id, "abandoned")
        return

    langfuse = Langfuse()
    ctx.add_shutdown_callback(lambda: asyncio.to_thread(langfuse.flush))
    engine = ExamEngine(definition, items, seed=session_id, config=EngineConfig())
    runner = MockRunner(
        session_id,
        engine,
        MockExaminer(AsyncAnthropic(), langfuse),
        store,
        LiveKitRoom(ctx.room),
        SystemClock(),
        items,
    )
    # A Mock that stops for any reason other than its own end counts as abandoned.
    ctx.add_shutdown_callback(runner.abandon)

    await ctx.connect(auto_subscribe=AutoSubscribe.SUBSCRIBE_NONE)
    inbox: asyncio.Queue[Inbox] = asyncio.Queue()
    tasks: set[asyncio.Task] = set()

    def from_candidate(identity: str) -> bool:
        participant = ctx.room.remote_participants.get(identity)
        return participant is not None and is_candidate(participant)

    async def read(reader: rtc.TextStreamReader, identity: str, topic: str) -> None:
        try:
            payload = await reader.read_all()
        except Exception:
            logger.exception("Could not read a message in Session %s", session_id)
            return
        if not from_candidate(identity) or runner.ended:
            return
        if topic == CHAT_TOPIC:
            inbox.put_nowait(CandidateText(payload))
        elif (message := parse_room_message(payload)) is not None:
            inbox.put_nowait(message)
        else:
            logger.warning("Dropped an invalid Mock message in Session %s", session_id)

    def on_stream(topic: str):
        def handler(reader: rtc.TextStreamReader, identity: str) -> None:
            task = asyncio.create_task(read(reader, identity, topic))
            tasks.add(task)  # keep a reference so it is not collected before it finishes
            task.add_done_callback(tasks.discard)

        return handler

    # Register before waiting, so nothing the Candidate sends first is lost.
    ctx.room.register_text_stream_handler(CHAT_TOPIC, on_stream(CHAT_TOPIC))
    ctx.room.register_text_stream_handler(MOCK_TOPIC, on_stream(MOCK_TOPIC))
    ctx.room.on(
        "participant_disconnected",
        lambda p: inbox.put_nowait(CandidateLeft()) if is_candidate(p) else None,
    )

    # The browser registers its handlers before it connects, so it can hear us once it is here.
    await ctx.wait_for_participant()
    with (
        langfuse.start_as_current_observation(
            name="mock",
            as_type="span",
            input={"session_id": session_id, "exam_definition": session["exam_definition_ref"]},
        ) as trace,
        propagate_attributes(session_id=session_id, trace_name="mock"),
    ):
        await runner.run(inbox)
        trace.update(output={"ended": runner.ended})


if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, prewarm_fnc=prewarm))

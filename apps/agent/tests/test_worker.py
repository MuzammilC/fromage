from types import SimpleNamespace

import pytest
from fromage_agent.protocol_generated import ExaminerTyping, RoomMessage
from fromage_agent.worker import CHAT_TOPIC, MOCK_TOPIC, LiveKitRoom, session_id_from_room


def test_session_id_comes_from_the_room_name():
    assert session_id_from_room("session-123") == "123"
    with pytest.raises(ValueError):
        session_id_from_room("other-room")


async def test_chat_and_mock_state_go_out_on_their_own_topics():
    sent = []

    async def send_text(text, topic):
        sent.append((topic, text))

    room = LiveKitRoom(SimpleNamespace(local_participant=SimpleNamespace(send_text=send_text)))
    await room.send_chat("Bonjour")
    await room.send_message(RoomMessage(ExaminerTyping(type="examiner_typing", typing=True)))

    assert sent[0] == (CHAT_TOPIC, "Bonjour")
    assert sent[1] == (MOCK_TOPIC, '{"type":"examiner_typing","typing":true}')

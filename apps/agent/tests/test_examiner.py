from contextlib import contextmanager
from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest
from fromage_agent.echo import ParaphraseError, Usage, cost_usd
from fromage_agent.examiner import (
    MAX_WORDS,
    MockExaminer,
    Turn,
    enforce_word_limit,
    load_prompt,
)


@dataclass
class Item:
    item_id: str = "item-1"
    type: str = "interaction_situation"
    questions: tuple = ()
    candidate_brief: str | None = "Vous achetez un billet de train."
    suggested_angles: tuple = ()
    examiner_role: str | None = "Vous êtes l'employé de la gare."
    examiner_only_data: dict | None = None
    expected_speech_acts: tuple = ()
    register: str | None = "vous"


@dataclass
class Ask:
    part: str = "interaction"
    reason: str = "candidate_turn"
    item: Item | None = field(default_factory=Item)
    candidate_text: str | None = "Bonjour, je voudrais un billet."
    may_wrap_up: bool = False
    follow_up_number: int | None = None


class FakeMessages:
    def __init__(self, replies):
        self.calls = []
        self._replies = list(replies)

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._replies.pop(0)


class FakeClient:
    def __init__(self, *replies):
        self.messages = FakeMessages(replies or [response("Bonjour.")])


def response(text="Bonjour.", usage=None, stop_reason="end_turn"):
    usage = usage or SimpleNamespace(
        input_tokens=50,
        output_tokens=10,
        cache_creation_input_tokens=0,
        cache_read_input_tokens=0,
    )
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=text)], usage=usage, stop_reason=stop_reason
    )


class FakeObservation:
    def __init__(self, kwargs):
        self.kwargs = kwargs
        self.updates = {}

    def update(self, **kwargs):
        self.updates.update(kwargs)


class FakeLangfuse:
    def __init__(self):
        self.observations = []

    @contextmanager
    def start_as_current_observation(self, **kwargs):
        obs = FakeObservation(kwargs)
        self.observations.append(obs)
        yield obs


def make(*replies):
    client = FakeClient(*replies)
    langfuse = FakeLangfuse()
    return MockExaminer(client, langfuse), client, langfuse


def system_blocks(call):
    return call["system"]


async def test_prefix_is_identical_across_parts_and_sessions_and_marked_for_caching():
    examiner, client, _ = make(response(), response(), response())
    await examiner.reply("s1", Ask(part="interview"), [])
    await examiner.reply("s1", Ask(part="role_play", item=Item(item_id="other")), [])
    await examiner.reply("s2", Ask(part="interview"), [])
    prefixes = [system_blocks(c)[0] for c in client.messages.calls]
    assert prefixes[0] == prefixes[1] == prefixes[2]
    assert prefixes[0]["cache_control"] == {"type": "ephemeral"}
    assert prefixes[0]["text"] == load_prompt().text


async def test_examiner_only_data_is_only_in_its_own_parts_block():
    secret = {"ticket_price": "12 euros"}
    examiner, client, _ = make(response(), response())
    await examiner.reply("s1", Ask(part="role_play", item=Item(examiner_only_data=secret)), [])
    await examiner.reply(
        "s1", Ask(part="monologue", item=Item(item_id="m", type="monologue_subject")), []
    )
    first, second = client.messages.calls
    assert "12 euros" in system_blocks(first)[1]["text"]
    assert "12 euros" not in system_blocks(first)[0]["text"]
    for block in system_blocks(second):
        assert "12 euros" not in block["text"]
    assert "12 euros" not in repr(second["messages"])


async def test_part_block_follows_prefix_and_names_the_part_item_and_role():
    examiner, client, _ = make()
    await examiner.reply("s1", Ask(part="role_play"), [])
    blocks = system_blocks(client.messages.calls[0])
    assert len(blocks) == 2
    text = blocks[1]["text"]
    assert "role_play" in text
    assert "Vous achetez un billet de train." in text
    assert "l'employé de la gare" in text


async def test_history_becomes_alternating_messages_and_candidate_text_is_last():
    examiner, client, _ = make()
    history = [Turn("examiner", "Bonjour."), Turn("candidate", "Bonjour, monsieur.")]
    await examiner.reply("s1", Ask(candidate_text="Un billet, s'il vous plaît."), history)
    messages = client.messages.calls[0]["messages"]
    assert messages[0]["role"] == "user"  # the API needs a user message first
    assert messages[-1] == {"role": "user", "content": "Un billet, s'il vous plaît."}


@pytest.mark.parametrize(
    ("reason", "needle"),
    [
        ("opening", "pose"),
        ("next_question", "question suivante"),
        ("reformulate", "reformule"),
        ("follow_up", "complémentaire"),
    ],
)
async def test_non_candidate_calls_end_with_a_bracketed_instruction(reason, needle):
    examiner, client, _ = make()
    await examiner.reply("s1", Ask(reason=reason, candidate_text=None), [Turn("examiner", "Q ?")])
    last = client.messages.calls[0]["messages"][-1]
    assert last["role"] == "user"
    assert last["content"].startswith("[") and needle in last["content"].lower()


async def test_reply_returns_text_and_cache_aware_usage():
    usage = SimpleNamespace(
        input_tokens=20,
        output_tokens=8,
        cache_creation_input_tokens=1200,
        cache_read_input_tokens=300,
    )
    examiner, _, _ = make(response("Bonjour, monsieur.", usage))
    result = await examiner.reply("s1", Ask(), [])
    assert result.text == "Bonjour, monsieur."
    assert result.usage == Usage(20, 8, cache_write_tokens=1200, cache_read_tokens=300)
    assert cost_usd(result.usage) > cost_usd(Usage(20, 8))


async def test_cache_fields_may_be_missing_or_none():
    usage = SimpleNamespace(
        input_tokens=5,
        output_tokens=2,
        cache_creation_input_tokens=None,
        cache_read_input_tokens=None,
    )
    examiner, _, _ = make(response("Oui.", usage))
    assert (await examiner.reply("s1", Ask(), [])).usage == Usage(5, 2)


async def test_trace_records_the_prompt_version_and_cache_aware_cost():
    examiner, _, langfuse = make()
    await examiner.reply("s1", Ask(), [])
    [obs] = langfuse.observations
    assert obs.kwargs["metadata"]["prompt_version"] == "examiner-v1"
    assert obs.kwargs["metadata"]["session_id"] == "s1"
    assert obs.kwargs["model"] == "claude-haiku-5-5"
    assert set(obs.updates["usage_details"]) >= {
        "input",
        "output",
        "cache_read_input",
        "cache_creation_input",
    }
    assert obs.updates["cost_details"]["total"] == pytest.approx(cost_usd(Usage(50, 10)))


async def test_long_replies_are_cut_to_the_word_limit():
    long = " ".join(["mot"] * 80) + "."
    examiner, _, _ = make(response(long))
    result = await examiner.reply("s1", Ask(), [])
    assert len(result.text.split()) <= MAX_WORDS


async def test_empty_reply_raises_with_the_usage_that_was_spent():
    examiner, _, _ = make(response("  ", stop_reason="max_tokens"))
    with pytest.raises(ParaphraseError) as error:
        await examiner.reply("s1", Ask(), [])
    assert error.value.usage == Usage(50, 10)


def test_enforce_word_limit_keeps_at_most_two_whole_sentences():
    text = "Un. Deux. Trois."
    assert enforce_word_limit(text) == "Un. Deux."


def test_enforce_word_limit_drops_a_second_sentence_that_goes_over():
    first = " ".join(["a"] * (MAX_WORDS - 2)) + "."
    assert enforce_word_limit(first + " b c d e f g.") == first


def test_enforce_word_limit_leaves_short_text_alone():
    assert enforce_word_limit("Bonjour.") == "Bonjour."


def test_prompt_is_versioned_states_the_limit_and_is_long_enough_to_cache():
    prompt = load_prompt()
    assert prompt.version == "examiner-v1"
    assert str(MAX_WORDS) in prompt.text
    # Haiku 5.5 caches prefixes of 512 tokens or more; French averages ~3-4 chars per token.
    assert len(prompt.text) > 512 * 5

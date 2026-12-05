"""Manual check: two real Haiku calls in one fake Session. The second must read the cache.

Run from the repo root (needs ANTHROPIC_API_KEY in apps/agent/.env.local or .env.secrets; costs about a cent):

    uv run --package fromage-agent python apps/agent/scripts/check_examiner_cache.py
"""

import asyncio
from dataclasses import dataclass
from pathlib import Path

from anthropic import AsyncAnthropic
from dotenv import load_dotenv
from fromage_agent.examiner import MockExaminer, Turn
from fromage_agent.usage import cost_usd
from langfuse import Langfuse

for name in (".env.local", ".env.secrets"):
    load_dotenv(Path(__file__).parents[1] / name)


@dataclass
class Item:
    type: str = "interaction_situation"
    questions: tuple = ()
    candidate_brief: str | None = "Vous voulez acheter un billet de train pour Lyon."
    suggested_angles: tuple = ()
    examiner_role: str | None = "Vous êtes l'employé du guichet de la gare."
    examiner_only_data: dict | None = None
    expected_speech_acts: tuple = ()
    register: str | None = "vous"


@dataclass
class Ask:
    part: str = "interaction"
    reason: str = "candidate_turn"
    item: Item | None = None
    candidate_text: str | None = None
    follow_up_number: int | None = None


async def main() -> None:
    client = AsyncAnthropic()
    examiner = MockExaminer(client, Langfuse())
    item = Item(examiner_only_data={"billet Lyon": "42 euros", "départ": "9 h 15"})
    history: list[Turn] = []
    for text in ["Bonjour, je voudrais un billet pour Lyon.", "Il coûte combien ?"]:
        reply = await examiner.reply("manual-check", Ask(item=item, candidate_text=text), history)
        history += [Turn("candidate", text), Turn("examiner", reply.text)]
        u = reply.usage
        print(f"> {text}\n< {reply.text}")
        print(
            f"  uncached={u.input_tokens} write={u.cache_write_tokens} "
            f"read={u.cache_read_tokens} out={u.output_tokens} cost=${cost_usd(u):.6f}"
        )
    print("OK: second call read the cache" if u.cache_read_tokens else "FAIL: no cache read")


asyncio.run(main())

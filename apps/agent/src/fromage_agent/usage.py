"""LLM token usage and what it costs (Claude Haiku)."""

from dataclasses import dataclass

MODEL = "claude-haiku-5-5"
# USD per token, for prompts up to 100K tokens.
INPUT_USD_PER_TOKEN = 0.10 / 1_000_000
OUTPUT_USD_PER_TOKEN = 0.50 / 1_000_000
# Prompt caching (5-minute entries): a write costs 1.25x the input rate, a read 0.1x.
CACHE_WRITE_USD_PER_TOKEN = 0.125 / 1_000_000
CACHE_READ_USD_PER_TOKEN = 0.01 / 1_000_000


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    """Uncached input tokens only. The API reports cached tokens separately."""
    output_tokens: int
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0


def cost_usd(usage: Usage) -> float:
    return (
        usage.input_tokens * INPUT_USD_PER_TOKEN
        + usage.output_tokens * OUTPUT_USD_PER_TOKEN
        + usage.cache_write_tokens * CACHE_WRITE_USD_PER_TOKEN
        + usage.cache_read_tokens * CACHE_READ_USD_PER_TOKEN
    )


class ExaminerError(RuntimeError):
    """The LLM call failed after consuming tokens, which still cost money."""

    def __init__(self, message: str, usage: Usage) -> None:
        super().__init__(message)
        self.usage = usage

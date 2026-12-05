# USD per million tokens (input, output), first-party API. The Examiner eval's judge uses the
# same Sonnet 5.5 rate; check the Anthropic pricing page when it changes.
PRICES_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.0, 10.0),
}


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """The cost of one call, or None when the model has no known price."""
    price = PRICES_PER_MTOK.get(model)
    if price is None:
        return None
    return (input_tokens * price[0] + output_tokens * price[1]) / 1_000_000

import pytest
from fromage_agent.usage import Usage, cost_usd


def test_cost_usd_uses_haiku_rates():
    # $0.10 / 1M input, $0.50 / 1M output
    assert cost_usd(Usage(1_000_000, 1_000_000)) == pytest.approx(0.60)
    assert cost_usd(Usage(0, 0)) == 0


def test_cost_usd_prices_cache_writes_and_reads_at_their_own_rates():
    usage = Usage(0, 0, cache_write_tokens=1_000_000, cache_read_tokens=1_000_000)
    assert cost_usd(usage) == pytest.approx(0.125 + 0.01)

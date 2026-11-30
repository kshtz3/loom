"""Pure cost arithmetic. No database, clock or network access.

Prices are per million tokens in whole currency units (for example USD). Costs are carried as
integer microcents (1 cent = 1_000_000 microcents) so sums are exact. An unknown price gives an
unknown cost (None), never zero.
"""
from decimal import ROUND_HALF_UP, Decimal

MICRO = 1_000_000
CENTS_PER_UNIT = 100
TOKENS_PER_PRICE_UNIT = 1_000_000


def _part(tokens: int, price_per_mtok: Decimal | None) -> int | None:
    """Cost of one token kind in microcents; zero tokens cost nothing even when the price is unknown."""
    if tokens == 0:
        return 0
    if price_per_mtok is None:
        return None
    # tokens / 1e6 * price units * 100 cents * 1e6 microcents = tokens * price * 100
    value = Decimal(tokens) * Decimal(price_per_mtok) * CENTS_PER_UNIT
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def call_cost_microcents(input_tokens: int, output_tokens: int, input_price: Decimal | None,
                         output_price: Decimal | None) -> int | None:
    """Cost of one call, or None when a price needed for a non-zero token count is unknown."""
    parts = (_part(input_tokens, input_price), _part(output_tokens, output_price))
    if any(part is None for part in parts):
        return None
    return sum(parts)


def to_cents(microcents: int) -> int:
    """Round microcents to whole cents, half up."""
    return (microcents + MICRO // 2) // MICRO


def limit_microcents(limit_cents: int) -> int:
    return limit_cents * MICRO


def percent_reached(spent_microcents: int, limit_cents: int, percent: int) -> bool:
    """True when spend is at or above `percent` of the limit. A zero limit is always reached."""
    return spent_microcents * 100 >= limit_microcents(limit_cents) * percent

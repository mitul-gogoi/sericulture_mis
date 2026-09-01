"""Exact rupee arithmetic.

Every monetary column is `NUMERIC(14, 2)` and every monetary value in Python is a
`Decimal`. Binary floats cannot represent decimal fractions exactly, so a float total
drifts with the order rows happen to be summed in -- which Postgres does not guarantee.
Before this module existed, the mirror's `SUM(yields.earning)` came back as
198957388.77999997 and `SUM(yields.sold_rate)` as 105946.34999999999.

That is cosmetic in a statistic and unacceptable in anything an auditor totals. The
sharpest case is `allocations`: `utilised` and `remaining` are denormalised running
totals that get `+=` and `-=` on every beneficiary registration, so under float the
invariant `utilised + remaining == allocated_amount_rs` slowly stops holding.

QUANTITIES DELIBERATELY STAY `float`. A weight reading of 35.4 kg carries far more
measurement error than float precision ever introduces, so exactness there buys nothing
and would spread `Decimal` across stock balances, land areas and GPS coordinates for no
benefit. `money_mul` is the one place a float quantity meets a Decimal rate.

Note that `Decimal * float` raises TypeError rather than coercing. That is the reason
this module is small and mandatory rather than optional: any site that forgets to convert
fails loudly at the first request instead of quietly banking a wrong number.
"""
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional, Union

__all__ = ["PAISA", "ZERO", "to_money", "money_or_none", "money_mul", "money_div"]

PAISA = Decimal("0.01")
ZERO = Decimal("0.00")

Numeric = Union[int, float, str, Decimal, None]


def to_money(value: Numeric, default: Decimal = ZERO) -> Decimal:
    """Coerce anything to an exact 2dp Decimal, rounding half up.

    Goes via `str()` for floats on purpose. `Decimal(0.1)` captures the full binary
    expansion (0.1000000000000000055511151231257827...) whereas `Decimal(str(0.1))` is
    exactly `Decimal("0.1")` -- `str()` on a float yields the shortest representation
    that round-trips, which is what we want when the value arrived as JSON.

    Blank and None both mean "not supplied" and give the default. This mirrors how the
    submission forms already treat an empty box: blank is not zero.
    """
    if value is None or value == "":
        return default
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return value.quantize(PAISA, rounding=ROUND_HALF_UP)


def money_or_none(value: Numeric) -> Optional[Decimal]:
    """Like `to_money`, but keeps "not supplied" distinct from zero.

    For the optional income fields, where a blank must stay NULL rather than becoming
    a declared income of nothing.
    """
    if value is None or value == "":
        return None
    return to_money(value)


def money_mul(quantity: Union[int, float, Decimal, None], rate: Numeric) -> Decimal:
    """quantity x rate, rounded to the paisa.

    The one sanctioned crossing between the float quantity world and the Decimal money
    world. Rounding happens once, here, rather than being left to accumulate.
    """
    if quantity is None:
        return ZERO
    if not isinstance(quantity, Decimal):
        quantity = Decimal(str(quantity))
    return (quantity * to_money(rate)).quantize(PAISA, rounding=ROUND_HALF_UP)


def money_div(total: Numeric, quantity: Union[int, float, Decimal, None]) -> Optional[Decimal]:
    """total / quantity, rounded to the paisa; None when the divisor is zero or absent.

    Used for the weighted-average sold rate in the Yield View, which is
    `SUM(earning) / SUM(sold_quantity)` -- correct at any aggregation width, and equal to
    the recorded rate when only one record contributes.
    """
    if quantity is None:
        return None
    if not isinstance(quantity, Decimal):
        quantity = Decimal(str(quantity))
    if quantity == 0:
        return None
    return (to_money(total) / quantity).quantize(PAISA, rounding=ROUND_HALF_UP)

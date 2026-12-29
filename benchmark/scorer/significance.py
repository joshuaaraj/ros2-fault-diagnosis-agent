"""The two statistics that docs/benchmark/scoring.md allows, both over scenarios."""
from decimal import ROUND_HALF_UP, Decimal
from math import comb, sqrt


def sign_test(wins, losses):
    """Return the exact two-sided p-value."""
    n = wins + losses
    return min(1.0, 2 * sum(comb(n, k) for k in range(min(wins, losses) + 1)) / 2 ** n)


def significant(wins, losses):
    return sign_test(wins, losses) < 0.05


def show_p(p):
    return str(Decimal(p).quantize(Decimal('0.001'), ROUND_HALF_UP))


def wilson(right, n):
    """Return the 95% Wilson interval as two fractions."""
    z = 1.959964
    centre = (right + z * z / 2) / (n + z * z)
    half = z / (n + z * z) * sqrt(right * (n - right) / n + z * z / 4)
    return max(0.0, centre - half), min(1.0, centre + half)

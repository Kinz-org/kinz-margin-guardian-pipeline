"""
Kinz Margin Guardian - COGS ceiling and margin stress grid.

``src.price_floor`` answers "how low can the competitor price go before a product
alerts?". A margin is squeezed from the other side too, when a supplier raises its
price, and in practice both happen together. This module answers:

  - ``cogs_ceiling``: the highest COGS (TND, to the millime) at which the real
    engine raises no alert, given today's competitor price;
  - ``stress_grid``: how many products alert for every combination of a
    competitor-price drop and a COGS rise.

With competitor price ``p``, B2B factor ``d`` and threshold ``t``, both margins stay
at or above ``t`` percent when::

    cogs <= p * (1 - t/100)          (B2C)
    cogs <= p * d * (1 - t/100)      (B2B, the binding one whenever d < 1)

``src.margin_engine`` rounds margins to 2 decimals before comparing them with the
threshold, so, as in ``price_floor``, the formula is only a starting point: the
ceiling is walked to the exact millime where ``compute_product_margins`` itself
starts alerting, and every grid cell is counted by calling the engine, so nothing
reported here can disagree with the alerts the pipeline sends.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from src.config import B2B_DISCOUNT_FACTOR, DEFAULT_ALERT_THRESHOLD_PCT
from src.margin_engine import compute_product_margins

MILLIME = 0.001
_MAX_STEPS = 10_000  # safety bound on the walk; real cases need a handful

DEFAULT_PRICE_DROPS_PCT: tuple[float, ...] = (0, 5, 10, 15, 20, 25)
DEFAULT_COGS_RISES_PCT: tuple[float, ...] = (0, 5, 10, 20, 30)


@dataclass(frozen=True)
class StressProduct:
    """One product as the grid sees it: a name, its COGS and today's competitor price."""
    name: str
    cogs_tnd: float
    competitor_price_tnd: float


def _validate_settings(threshold_pct: float, b2b_discount: float) -> None:
    if not math.isfinite(threshold_pct) or not 0 <= threshold_pct < 100:
        raise ValueError(
            f"threshold must be at least 0 and below 100%, got {threshold_pct}: "
            "no COGS can reach a margin of 100% or more"
        )
    if not math.isfinite(b2b_discount) or b2b_discount <= 0:
        raise ValueError(f"B2B discount factor must be positive, got {b2b_discount}")


def _alerts(cogs: float, price: float, threshold_pct: float, b2b_discount: float) -> bool:
    r = compute_product_margins(0, "", cogs, price, threshold_pct, b2b_discount)
    return r.b2c_alert or r.b2b_alert


def exact_cogs_ceiling(
    competitor_price: float,
    threshold_pct: float = DEFAULT_ALERT_THRESHOLD_PCT,
    b2b_discount: float = B2B_DISCOUNT_FACTOR,
) -> float:
    """The unrounded ceiling from the formula, before the engine's rounding."""
    if not math.isfinite(competitor_price) or competitor_price <= 0:
        raise ValueError(f"competitor price must be a positive number, got {competitor_price}")
    _validate_settings(threshold_pct, b2b_discount)
    return competitor_price * min(1.0, b2b_discount) * (1 - threshold_pct / 100)


def cogs_ceiling(
    competitor_price: float,
    threshold_pct: float = DEFAULT_ALERT_THRESHOLD_PCT,
    b2b_discount: float = B2B_DISCOUNT_FACTOR,
) -> float:
    """Highest COGS, to the millime, at which neither channel alerts.

    Agrees with ``compute_product_margins`` by construction: the engine raises no
    alert at the returned COGS and raises one at the returned COGS plus 1 millime.

    Raises ``ValueError`` for a non-positive price or discount, a threshold outside
    ``[0, 100)``, or a price so low that even a 1-millime COGS alerts.
    """
    exact = exact_cogs_ceiling(competitor_price, threshold_pct, b2b_discount)
    cogs = max(MILLIME, round(math.floor(exact / MILLIME) * MILLIME, 3))

    steps = 0
    # Float safety: if the floored value still alerts, move down until it doesn't.
    while _alerts(cogs, competitor_price, threshold_pct, b2b_discount):
        if cogs <= MILLIME:
            raise ValueError(
                f"no positive COGS keeps a {threshold_pct:g}% margin at a competitor "
                f"price of {competitor_price} TND"
            )
        cogs = round(cogs - MILLIME, 3)
        steps += 1
        if steps > _MAX_STEPS:  # pragma: no cover - would mean the engine changed
            raise RuntimeError("COGS ceiling search did not converge")
    # Then up, while the engine's 2-decimal rounding still lets it through.
    while True:
        higher = round(cogs + MILLIME, 3)
        if _alerts(higher, competitor_price, threshold_pct, b2b_discount):
            break
        cogs = higher
        steps += 1
        if steps > _MAX_STEPS:  # pragma: no cover
            raise RuntimeError("COGS ceiling search did not converge")
    return cogs


def _validate_steps(price_drops_pct: Sequence[float], cogs_rises_pct: Sequence[float]) -> None:
    if not price_drops_pct or not cogs_rises_pct:
        raise ValueError("the grid needs at least one price drop and one COGS rise")
    for drop in price_drops_pct:
        if not math.isfinite(drop) or not 0 <= drop < 100:
            raise ValueError(f"price drops must be at least 0 and below 100%, got {drop:g}")
    for rise in cogs_rises_pct:
        if not math.isfinite(rise) or rise < 0:
            raise ValueError(f"COGS rises must be 0% or more, got {rise:g}")


def shocked(product: StressProduct, drop_pct: float, rise_pct: float) -> tuple[float, float]:
    """``(cogs, competitor_price)`` after a COGS rise and a price drop, to the millime."""
    return (
        round(product.cogs_tnd * (1 + rise_pct / 100), 3),
        round(product.competitor_price_tnd * (1 - drop_pct / 100), 3),
    )


def alerting_products(
    products: Sequence[StressProduct],
    drop_pct: float,
    rise_pct: float,
    threshold_pct: float = DEFAULT_ALERT_THRESHOLD_PCT,
    b2b_discount: float = B2B_DISCOUNT_FACTOR,
) -> list[str]:
    """Names of the products that alert after the given price drop and COGS rise."""
    names = []
    for p in products:
        cogs, price = shocked(p, drop_pct, rise_pct)
        if _alerts(cogs, price, threshold_pct, b2b_discount):
            names.append(p.name)
    return names


def stress_grid(
    products: Sequence[StressProduct],
    price_drops_pct: Sequence[float] = DEFAULT_PRICE_DROPS_PCT,
    cogs_rises_pct: Sequence[float] = DEFAULT_COGS_RISES_PCT,
    threshold_pct: float = DEFAULT_ALERT_THRESHOLD_PCT,
    b2b_discount: float = B2B_DISCOUNT_FACTOR,
) -> list[list[int]]:
    """Alerting-product counts: ``grid[i][j]`` is for ``price_drops_pct[i]`` and ``cogs_rises_pct[j]``.

    Each cell is counted by running every product through ``compute_product_margins``
    at the shocked price and COGS (both rounded to the millime).
    """
    _validate_settings(threshold_pct, b2b_discount)
    _validate_steps(price_drops_pct, cogs_rises_pct)
    return [
        [len(alerting_products(products, d, r, threshold_pct, b2b_discount)) for r in cogs_rises_pct]
        for d in price_drops_pct
    ]

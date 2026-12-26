"""Margin stress grid: what if competitor prices fall and supplier costs rise at once?

Prints two things for the demo catalogue (the same synthetic products and simulated
competitor prices as ``scripts/demo.py``):

  1. per product, the COGS ceiling: the highest cost (to the millime) at which
     neither the B2C nor the B2B margin falls below the alert threshold at today's
     competitor price, and how much the current COGS can still rise;
  2. a grid of how many products would alert for each combination of a
     competitor-price drop (rows) and a COGS rise (columns).

Every number comes from the real ``src.margin_engine``, so the 0% / 0% cell is
exactly the number of products ``scripts/demo.py`` flags ALERT for the same seed.

No Docker, no Postgres, no secrets.

Usage:
    python scripts/stress_grid.py                       # seed 42, default steps
    python scripts/stress_grid.py --price-drops 0,10,20 --cogs-rises 0,15,30
    python scripts/stress_grid.py --threshold 35 --json /tmp/stress.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.demo import DEMO_PRODUCTS, simulate_competitor_prices
from src.config import B2B_DISCOUNT_FACTOR, DEFAULT_ALERT_THRESHOLD_PCT
from src.stress import (
    DEFAULT_COGS_RISES_PCT,
    DEFAULT_PRICE_DROPS_PCT,
    StressProduct,
    alerting_products,
    cogs_ceiling,
    stress_grid,
)


def demo_products(seed: int) -> list[StressProduct]:
    prices = simulate_competitor_prices(DEMO_PRODUCTS, seed)
    return [StressProduct(p.name, p.cogs_tnd, prices[p.product_id]) for p in DEMO_PRODUCTS]


def ceiling_rows(products: list[StressProduct], threshold_pct: float, b2b_discount: float) -> list[dict]:
    rows = []
    for p in products:
        ceiling = cogs_ceiling(p.competitor_price_tnd, threshold_pct, b2b_discount)
        room = round(ceiling - p.cogs_tnd, 3)
        rows.append({
            "product_name": p.name,
            "cogs_tnd": p.cogs_tnd,
            "competitor_price_tnd": p.competitor_price_tnd,
            "cogs_ceiling_tnd": ceiling,
            "cogs_room_tnd": room,
            "cogs_room_pct": round(room / p.cogs_tnd * 100, 2),
            "alerting": room < 0,
        })
    return rows


def _table(headers: tuple[str, ...], cells: list[tuple[str, ...]]) -> str:
    widths = [max(len(h), *(len(c[i]) for c in cells)) for i, h in enumerate(headers)]
    lines = ["  ".join(h.ljust(w) for h, w in zip(headers, widths, strict=True))]
    lines.append("  ".join("-" * w for w in widths))
    lines += ["  ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)) for row in cells]
    return "\n".join(lines)


def render_ceilings(rows: list[dict]) -> str:
    headers = ("Product", "COGS", "Competitor", "COGS ceiling", "COGS room", "Room %", "Status")
    return _table(headers, [
        (
            r["product_name"],
            f"{r['cogs_tnd']:.3f}",
            f"{r['competitor_price_tnd']:.3f}",
            f"{r['cogs_ceiling_tnd']:.3f}",
            f"{r['cogs_room_tnd']:+.3f}",
            f"{r['cogs_room_pct']:+.2f}%",
            "ALERT" if r["alerting"] else "ok",
        )
        for r in rows
    ])


def render_grid(grid: list[list[int]], drops: list[float], rises: list[float], total: int) -> str:
    headers = ("Price drop \\ COGS rise", *(f"+{r:g}%" for r in rises))
    return _table(headers, [
        (f"-{d:g}%", *(f"{n}/{total}" for n in row)) for d, row in zip(drops, grid, strict=True)
    ])


def parse_percent_list(option: str, raw: str) -> list[float]:
    """``"0,5,10"`` -> ``[0.0, 5.0, 10.0]``; a one-line ``ValueError`` on anything else."""
    try:
        values = [float(v) for v in raw.split(",") if v.strip()]
    except ValueError:
        raise ValueError(f"{option} expects comma-separated numbers, got {raw!r}") from None
    if not values:
        raise ValueError(f"{option} expects at least one number")
    return values


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", type=int, default=42, help="RNG seed for the simulated competitor prices.")
    parser.add_argument("--price-drops", default=",".join(f"{v:g}" for v in DEFAULT_PRICE_DROPS_PCT),
                        help="Comma-separated competitor-price drops in %% (grid rows).")
    parser.add_argument("--cogs-rises", default=",".join(f"{v:g}" for v in DEFAULT_COGS_RISES_PCT),
                        help="Comma-separated COGS rises in %% (grid columns).")
    parser.add_argument("--threshold", type=float, default=DEFAULT_ALERT_THRESHOLD_PCT,
                        help=f"Alert threshold in %% (default {DEFAULT_ALERT_THRESHOLD_PCT}).")
    parser.add_argument("--b2b-discount", type=float, default=B2B_DISCOUNT_FACTOR,
                        help=f"B2B price = competitor price x this factor (default {B2B_DISCOUNT_FACTOR}).")
    parser.add_argument("--json", type=Path, default=None, help="Also write the ceilings and the grid as JSON.")
    args = parser.parse_args(argv)

    products = demo_products(args.seed)
    try:
        args.price_drops = parse_percent_list("--price-drops", args.price_drops)
        args.cogs_rises = parse_percent_list("--cogs-rises", args.cogs_rises)
        grid = stress_grid(products, args.price_drops, args.cogs_rises, args.threshold, args.b2b_discount)
        rows = ceiling_rows(products, args.threshold, args.b2b_discount)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(render_ceilings(rows))
    print(f"\nProducts alerting (threshold {args.threshold:g}%, B2B factor {args.b2b_discount:g}):")
    print(render_grid(grid, args.price_drops, args.cogs_rises, len(products)))

    worst = alerting_products(products, args.price_drops[-1], args.cogs_rises[-1],
                              args.threshold, args.b2b_discount)
    safe = [p.name for p in products if p.name not in worst]
    if safe:
        print(f"\nStill safe at -{args.price_drops[-1]:g}% / +{args.cogs_rises[-1]:g}%: {', '.join(safe)}")

    if args.json:
        payload = {
            "seed": args.seed,
            "threshold_pct": args.threshold,
            "b2b_discount": args.b2b_discount,
            "price_drops_pct": args.price_drops,
            "cogs_rises_pct": args.cogs_rises,
            "grid": grid,
            "products": rows,
        }
        args.json.write_text(json.dumps(payload, indent=2))
        print(f"\nWrote the grid and {len(rows)} product rows to {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

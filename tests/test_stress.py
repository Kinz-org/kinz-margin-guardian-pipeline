"""Tests for the COGS ceiling and the margin stress grid (src/stress.py) and its CLI.

Like the price floor, these numbers are only worth printing if they agree with the
engine that sends the alerts, so the key tests pin them against
``compute_product_margins`` directly rather than against the formula.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.demo import DEMO_PRODUCTS, run_demo, simulate_competitor_prices
from scripts.stress_grid import demo_products, main, parse_percent_list
from src.margin_engine import compute_product_margins
from src.stress import (
    StressProduct,
    alerting_products,
    cogs_ceiling,
    exact_cogs_ceiling,
    shocked,
    stress_grid,
)


def _alerts(cogs, price, threshold=40.0, discount=0.85):
    r = compute_product_margins(1, "x", cogs, price, threshold, discount)
    return r.b2c_alert or r.b2b_alert


class TestCogsCeiling:
    @pytest.mark.parametrize("product", DEMO_PRODUCTS, ids=lambda p: p.name)
    def test_ceiling_is_the_engine_boundary_for_demo_prices(self, product):
        price = simulate_competitor_prices(DEMO_PRODUCTS, 42)[product.product_id]
        ceiling = cogs_ceiling(price)
        assert not _alerts(ceiling, price)
        assert _alerts(round(ceiling + 0.001, 3), price)

    @pytest.mark.parametrize("price", [1.0, 18.355, 25.0, 58.819, 123.456, 999.0])
    @pytest.mark.parametrize("threshold", [0.0, 15.0, 40.0, 72.5])
    @pytest.mark.parametrize("discount", [0.7, 0.85, 1.0, 1.2])
    def test_ceiling_is_the_engine_boundary_across_settings(self, price, threshold, discount):
        ceiling = cogs_ceiling(price, threshold, discount)
        assert not _alerts(ceiling, price, threshold, discount)
        assert _alerts(round(ceiling + 0.001, 3), price, threshold, discount)

    def test_ceiling_is_close_to_the_formula(self):
        # 100 * 0.85 * 0.6 = 51.0; rounding may add a few millimes, never more.
        assert exact_cogs_ceiling(100.0) == pytest.approx(51.0)
        assert 51.0 <= cogs_ceiling(100.0) < 51.01

    def test_b2c_binds_when_b2b_factor_is_above_one(self):
        assert exact_cogs_ceiling(100.0, 40.0, 1.2) == pytest.approx(60.0)

    def test_ceiling_and_price_floor_are_inverse(self):
        from src.price_floor import price_floor
        # At the floor price for a COGS, that COGS must sit at or under the ceiling.
        for cogs in (6.0, 19.0, 30.0):
            assert cogs_ceiling(price_floor(cogs)) >= cogs

    @pytest.mark.parametrize(
        "args",
        [(0.0,), (-5.0,), (float("nan"),), (10.0, 100.0), (10.0, -1.0), (10.0, 40.0, 0.0)],
    )
    def test_rejects_invalid_input(self, args):
        with pytest.raises(ValueError):
            cogs_ceiling(*args)

    def test_price_too_low_for_any_cogs(self):
        with pytest.raises(ValueError, match="no positive COGS"):
            cogs_ceiling(0.001, 40.0, 0.85)


class TestStressGrid:
    PRODUCTS = [
        StressProduct("cheap", cogs_tnd=10.0, competitor_price_tnd=40.0),  # lots of room
        StressProduct("tight", cogs_tnd=10.0, competitor_price_tnd=20.0),  # B2B 41.18%: just ok
        StressProduct("under", cogs_tnd=10.0, competitor_price_tnd=15.0),  # already alerting
    ]

    def test_shocked_rounds_to_the_millime(self):
        p = StressProduct("x", 10.0, 33.333)
        assert shocked(p, 10, 5) == (10.5, 30.0)
        assert shocked(p, 0, 0) == (10.0, 33.333)

    def test_grid_shape_and_known_counts(self):
        grid = stress_grid(self.PRODUCTS, [0, 10, 60], [0, 50, 200])
        assert len(grid) == 3 and all(len(row) == 3 for row in grid)
        assert grid[0][0] == 1  # only "under"
        assert grid[1][0] == 2  # -10% pushes "tight" under
        assert grid[0][1] == 2  # +50% COGS too
        assert grid[2][2] == 3  # everything breaks eventually

    def test_every_cell_matches_the_engine_for_the_demo_catalogue(self):
        products = demo_products(42)
        drops, rises = [0, 5, 12.5, 25, 50], [0, 7, 20, 40]
        grid = stress_grid(products, drops, rises)
        for i, d in enumerate(drops):
            for j, r in enumerate(rises):
                expected = sum(
                    _alerts(round(p.cogs_tnd * (1 + r / 100), 3), round(p.competitor_price_tnd * (1 - d / 100), 3))
                    for p in products
                )
                assert grid[i][j] == expected, (d, r)

    def test_counts_never_decrease_along_either_axis(self):
        grid = stress_grid(demo_products(7), list(range(0, 60, 5)), list(range(0, 100, 10)))
        for row in grid:
            assert row == sorted(row)
        for col in zip(*grid, strict=True):
            assert list(col) == sorted(col)

    def test_zero_shock_cell_matches_the_demo_alerts(self):
        for seed in (1, 7, 42):
            alerting_in_demo = sum(r.b2c_alert or r.b2b_alert for r in run_demo(seed))
            assert stress_grid(demo_products(seed), [0], [0]) == [[alerting_in_demo]]

    def test_alerting_products_names_the_ones_that_alert(self):
        assert alerting_products(self.PRODUCTS, 0, 0) == ["under"]

    @pytest.mark.parametrize(
        "drops, rises",
        [([], [0]), ([0], []), ([100], [0]), ([-1], [0]), ([0], [-0.5]), ([float("nan")], [0])],
    )
    def test_rejects_invalid_steps(self, drops, rises):
        with pytest.raises(ValueError):
            stress_grid(self.PRODUCTS, drops, rises)


class TestCli:
    def test_default_run_prints_ceilings_and_grid(self, capsys):
        assert main(["--seed", "42"]) == 0
        out = capsys.readouterr().out
        assert "COGS ceiling" in out
        for p in DEMO_PRODUCTS:
            assert p.name in out
        assert "Price drop \\ COGS rise" in out

    def test_json_output_matches_the_library(self, tmp_path):
        path = tmp_path / "stress.json"
        assert main(["--seed", "42", "--price-drops", "0,10", "--cogs-rises", "0,15", "--json", str(path)]) == 0
        data = json.loads(path.read_text())
        assert data["price_drops_pct"] == [0, 10] and data["cogs_rises_pct"] == [0, 15]
        assert data["grid"] == stress_grid(demo_products(42), [0, 10], [0, 15])
        assert len(data["products"]) == 5
        for row in data["products"]:
            assert row["cogs_ceiling_tnd"] == cogs_ceiling(row["competitor_price_tnd"])
            assert row["alerting"] == _alerts(row["cogs_tnd"], row["competitor_price_tnd"])

    @pytest.mark.parametrize(
        "argv",
        [["--price-drops", "5,abc"], ["--price-drops", "100"], ["--cogs-rises", "-5"], ["--threshold", "100"]],
    )
    def test_bad_input_is_a_one_line_error(self, argv, capsys):
        assert main(argv) == 2
        err = capsys.readouterr().err
        assert err.startswith("error: ")
        assert err.strip().count("\n") == 0
        assert "Traceback" not in err

    def test_parse_percent_list(self):
        assert parse_percent_list("--x", "0, 5,10.5") == [0.0, 5.0, 10.5]
        with pytest.raises(ValueError, match="--x"):
            parse_percent_list("--x", "a")

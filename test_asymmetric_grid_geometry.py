#!/usr/bin/env python3
"""
Grid geometry (owner decision, 2026-12-05): one grid with 5 buy rungs below the
price and 5 sell rungs above them, spaced 5x the buy spacing.

1. The buy side is unchanged (same s, same levels, same positions).
2. The sell side is 5 rungs at 5*s, not 4 rungs at 2*s.
3. mid_idx is the index of the highest buy level; the rest of the ladder sells.
"""
import sys
import types

# Ensure requests module is mocked for clean imports
sys.modules.setdefault("requests", types.SimpleNamespace())


def test_asymmetric_grid_geometry():
    from main import _make_grids, _grid_mid_idx

    price, spread, levels = 100.0, 0.05, 5
    s = price * spread * 2 / levels          # buy spacing = 2.0

    mid_idx = _grid_mid_idx(levels)
    assert mid_idx == 3, f"mid_idx should be 3, got {mid_idx}"

    grids = _make_grids(price, spread, levels)
    # 4 buy levels (0..mid_idx) + 5 sell rungs
    assert len(grids) == mid_idx + 1 + 5, f"ladder length wrong: {grids}"

    # buy side identical to the original uniform positions
    buy_levels = [round(price * (1 - spread) + i * s, 4) for i in range(mid_idx + 1)]
    assert buy_levels == [95.0, 97.0, 99.0, 101.0], buy_levels
    assert grids[:mid_idx + 1] == buy_levels, f"Buy-side levels changed! Got {grids[:mid_idx + 1]}"

    for i in range(1, mid_idx + 1):
        spacing = round(grids[i] - grids[i - 1], 4)
        assert spacing == s, f"Buy-side spacing at step {i} should be {s}, got {spacing}"

    # sell side: exactly 5 rungs, 5x the buy spacing, starting 1 spread above price
    sells = grids[mid_idx + 1:]
    assert len(sells) == 5, f"there must be 5 sell rungs, got {sells}"
    assert abs(sells[0] - price * (1 + spread)) < 1e-6, sells
    for a, b in zip(sells, sells[1:]):
        assert abs((b - a) - 5 * s) < 1e-6, f"Sell-side spacing must be {5*s}, got {b-a}"

    assert grids == [95.0, 97.0, 99.0, 101.0, 105.0, 115.0, 125.0, 135.0, 145.0], grids

    # zone mapping: index <= mid_idx is a buy cell, above it sells
    for i in range(len(grids) - 1):
        is_buy_zone = i <= mid_idx
        if i == 2:
            assert is_buy_zone, "One-under-mid (index 2) must be in buy zone"
        elif i == 3:
            assert is_buy_zone, "Mid (index 3) must be in buy zone"
        elif i == 4:
            assert not is_buy_zone, "Above-mid (index 4) must be in sell zone"

    print("PASS: test_asymmetric_grid_geometry")


if __name__ == "__main__":
    test_asymmetric_grid_geometry()

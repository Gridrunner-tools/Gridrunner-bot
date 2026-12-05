"""Re-centering must never re-price a held lot.

Replaces the old #153 suite, which asserted the weighted-average remap/merge that
the owner has now ruled was never supposed to exist (2026-12-05): "new buys but
the sell point do not move so it NEVER sells for a loss".
"""
import os
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from main import (  # noqa: E402
    _grid_extend_down, _grid_extend_up, _grid_shift_positions, _make_grids,
)


def test_recenter_block_shifts_instead_of_remapping():
    source = Path(os.path.join(HERE, "main.py")).read_text()
    recenter = source.index("# ── Grid re-centering")
    crossing = source.index("_grid_crossed_buy_indices(", recenter)
    block = source[recenter:crossing]
    assert "_grid_remap_filled(" not in block
    assert "_grid_merge_filled(" not in block
    assert "_grid_extend_down(" in block
    assert "_grid_extend_up(" in block
    assert 'while state["running"] and state["strategy"]=="grid"' in source


def test_downward_recenter_keeps_every_held_sell_point():
    gs = {"grids": _make_grids(100.0, 0.05, 5), "mid_idx": 3,
          "filled": {1: {"price": 96.0, "amount": 1.0},
                     2: {"price": 98.5, "amount": 2.0}}}
    before = {i: gs["grids"][i + 1] for i in gs["filled"]}
    delta = _grid_extend_down(gs, gs["grids"][0] * 0.7)
    assert delta > 0
    for old, sell in before.items():
        new = old + delta
        assert gs["filled"][new]["price"] == (96.0 if old == 1 else 98.5)
        assert gs["grids"][new + 1] == sell


def test_upward_recenter_keeps_every_held_sell_point():
    gs = {"grids": _make_grids(100.0, 0.05, 5), "mid_idx": 3,
          "filled": {1: {"price": 96.0, "amount": 1.0}}}
    sell_before = gs["grids"][2]
    assert _grid_extend_up(gs, gs["grids"][-1] * 1.4) > 0
    assert gs["grids"][2] == sell_before
    assert gs["filled"][1]["price"] == 96.0


def test_shift_positions_moves_grid_lots_only():
    positions = [{"price": 96, "amount": 1, "grid": 1, "strategy": "Grid"},
                 {"price": 96, "amount": 1, "grid": 1, "strategy": "DCA"},
                 {"price": 80, "amount": 1, "strategy": "AI"}]
    _grid_shift_positions(positions, 2)
    assert positions[0]["grid"] == 3
    assert positions[1]["grid"] == 1
    assert "grid" not in positions[2]


def test_no_position_is_ever_re_priced():
    gs = {"grids": _make_grids(100.0, 0.05, 5), "mid_idx": 3,
          "filled": {0: {"price": 95.5, "amount": 1.0}}}
    entry = gs["filled"][0]["price"]
    _grid_extend_down(gs, 50.0)
    _grid_extend_up(gs, 500.0)
    for lot in gs["filled"].values():
        assert lot["price"] == entry

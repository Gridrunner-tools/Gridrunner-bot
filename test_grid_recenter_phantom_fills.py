"""Re-centering must never re-price a held lot or move a sell point.

The ladder shifts both ways: down it adds buy rungs below and leaves every sell
point in place; up past the top sell point it starts a clean grid at the new
price. Owner (2026-12-05): "It better dynamically shift down (leaving the
original sell points IN PLACE".
"""
import os
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from main import (  # noqa: E402
    _grid_extend_down, _grid_fresh_at, _grid_shift_positions, _make_grids,
)


def _gs(lots=None):
    grids = _make_grids(100.0, 0.05, 5)
    mid = 3
    return {"grids": grids, "mid_idx": mid, "filled": dict(lots or {}),
            "sell_points": list(grids[mid + 1:]), "levels": 5, "spread": 0.05}


def test_recenter_block_shifts_instead_of_remapping():
    source = Path(os.path.join(HERE, "main.py")).read_text()
    recenter = source.index("# ── Grid re-centering")
    crossing = source.index("_grid_crossed_buy_indices(", recenter)
    block = source[recenter:crossing]
    assert "_grid_remap_filled(" not in block
    assert "_grid_merge_filled(" not in block
    assert "_grid_extend_down(" in block
    assert "_grid_fresh_at(" in block
    assert 'while state["running"] and state["strategy"]=="grid"' in source


def test_downward_recenter_keeps_every_held_sell_point():
    gs = _gs({1: {"price": 96.0, "amount": 1.0},
              2: {"price": 98.5, "amount": 2.0}})
    before = list(gs["sell_points"])
    delta = _grid_extend_down(gs, gs["grids"][0] * 0.7)
    assert delta > 0
    for p in before:
        assert p in gs["sell_points"], p
    assert [p for p in gs["sell_points"] if p in before] == before
    assert sorted(l["price"] for l in gs["filled"].values()) == [96.0, 98.5]


def test_upward_recenter_keeps_every_held_sell_point():
    gs = _gs({1: {"price": 96.0, "amount": 1.0}})
    before = list(gs["sell_points"])
    _grid_fresh_at(gs, gs["grids"][-1] * 1.4)
    for p in before:
        assert p in gs["sell_points"], p
    assert list(gs["filled"].values())[0]["price"] == 96.0


def test_shift_positions_moves_grid_lots_only():
    positions = [{"price": 96, "amount": 1, "grid": 1, "strategy": "Grid"},
                 {"price": 96, "amount": 1, "grid": 1, "strategy": "DCA"},
                 {"price": 80, "amount": 1, "strategy": "AI"}]
    _grid_shift_positions(positions, 2)
    assert positions[0]["grid"] == 3
    assert positions[1]["grid"] == 1
    assert "grid" not in positions[2]


def test_no_position_is_ever_re_priced():
    gs = _gs({0: {"price": 95.5, "amount": 1.0}})
    entry = gs["filled"][0]["price"]
    _grid_extend_down(gs, 50.0)
    _grid_fresh_at(gs, 500.0)
    for lot in gs["filled"].values():
        assert lot["price"] == entry

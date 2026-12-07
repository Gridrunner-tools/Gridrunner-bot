#!/usr/bin/env python3
"""A held lot can never be stranded.

Live 2026-12-07 15:29 UTC: the grid had lots at cells 3 and 4, then bought
cell 3 again and took the older lot's place in `filled`. The lot bought at
$47,120.72 stayed in `state["positions"]` but left `filled`, and the sell path
reads `filled` only - so it could never sell.

Root cause: the saved book is JSON, so a restored `filled` came back with
STRING keys ("3"). `_cell_has_lot(filled, 3, grids)` compared an int against
those keys, did not see the lot, and let the buy through; the buy then wrote
the int key 3 next to the string key "3", and the next save kept only one of
them.

These tests pin: (a) a restored string key is seen, (b) the book is re-keyed to
int cells, (c) the newest lot wins when both twins exist, and (d) any Grid
position with no `filled` entry is re-attached with its own sell line by the
per-loop self-heal, so it is sellable again.
"""
import json
import os
import sys
import types
from pathlib import Path

sys.modules.setdefault("requests", types.SimpleNamespace())
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import main  # noqa: E402


def _gs(lots=None, price=47100.0, levels=8, spread=0.05):
    grids = main._make_grids(price, spread, levels)
    mid = main._grid_mid_idx(levels)
    return {"grids": grids, "mid_idx": mid, "filled": dict(lots or {}),
            "sell_points": list(grids[mid + 1:]), "levels": levels,
            "spread": spread, "seeded": True}


def _lot(price, amount, line):
    return {"price": price, "amount": amount, "sell_price": line}


def _clean_book():
    main.state["positions"] = []
    main.state["grid_pairs"] = {}
    main.state["grid_filled"] = {}


def test_cell_has_lot_sees_a_json_restored_string_key():
    gs = _gs()
    filled = json.loads(json.dumps({"3": _lot(46510.5, 0.0013, 50000.0)}))
    assert list(filled) == ["3"]                  # what a saved book looks like
    assert main._cell_has_lot(filled, 3, gs["grids"]) is True
    assert main._cell_has_lot(filled, 2, gs["grids"]) is False
    assert main._cell_has_lot({3: _lot(46510.5, 0.0013, 50000.0)}, 3,
                              gs["grids"]) is True


def test_normalize_filled_makes_a_restored_book_match_the_cells():
    gs = _gs(json.loads(json.dumps({
        "3": _lot(46510.5, 0.0013, 50000.0),
        "4": _lot(47120.7, 0.0012, 50171.0)})))
    out = main._grid_normalize_filled(gs)
    assert sorted(out) == [3, 4]
    assert gs["filled"] is out
    assert main._cell_has_lot(gs["filled"], 3, gs["grids"]) is True
    assert main._cell_has_lot(gs["filled"], 5, gs["grids"]) is False


def test_int_and_string_twin_of_one_cell_keeps_the_newest_lot():
    """The overwrite itself: "3" held the older lot, 3 is the new buy."""
    gs = _gs({"3": _lot(47120.72, 0.001296, 50171.48),
              3: _lot(47027.73, 0.001303, 50078.49)})
    main._grid_normalize_filled(gs)
    assert list(gs["filled"]) == [3]
    assert gs["filled"][3]["price"] == 47027.73


def test_stranded_lot_is_reattached_with_its_own_sell_line():
    _clean_book()
    gs = _gs({3: _lot(47027.73, 0.001303, 50078.49)})
    main.state["positions"] = [
        {"price": 47027.73, "amount": 0.001303, "grid": 3,
         "sell_price": 50078.49, "strategy": "Grid"},
        {"price": 47120.72, "amount": 0.001296, "grid": 3,
         "sell_price": 50171.48, "strategy": "Grid"},
    ]
    main.state["grid_pairs"] = {"BTC/USDC": gs}
    assert main._grid_reattach_stranded_lots(gs, "BTC/USDC") == 1
    keys = [k for k, v in gs["filled"].items()
            if abs(v["price"] - 47120.72) < 1e-6]
    assert len(keys) == 1
    key = keys[0]
    assert key <= main.LOT_KEY_OFFSET            # its own key, never a cell
    assert gs["filled"][key]["sell_price"] == 50171.48   # its own line, unchanged
    # Sellable at its own line, never below it.
    assert key in main._sellable_lots(gs["filled"], 50171.48)
    assert key not in main._sellable_lots(gs["filled"], 50171.47)
    # The position carries the same key, so a sell removes it from the book.
    pos = [p for p in main.state["positions"] if p["price"] == 47120.72][0]
    assert pos["grid"] == key
    # Idempotent: the next loop pass heals nothing.
    assert main._grid_reattach_stranded_lots(gs, "BTC/USDC") == 0
    _clean_book()


def test_reattached_lot_without_a_line_gets_five_x_its_own_spacing():
    _clean_book()
    gs = _gs()
    p = {"price": 46510.5, "amount": 0.001, "strategy": "Grid"}
    assert main._grid_reattach_stranded_lots(gs, "BTC/USDC", positions=[p]) == 1
    line = gs["filled"][p["grid"]]["sell_price"]
    spacing = main._grid_buy_spacing_for_price(gs, 46510.5)
    assert spacing > 0
    assert line > 46510.5
    assert abs(line - round(46510.5 + main.SELL_SPACING_MULT * spacing, 2)) < 1e-9
    _clean_book()


def test_grid_loop_normalizes_and_heals_before_any_buy_or_sell():
    src = Path(os.path.join(HERE, "main.py")).read_text()
    # The authoritative grid loop guard is untouched.
    assert 'while state["running"] and state["strategy"]=="grid"' in src
    norm = src.index("\n                _grid_normalize_filled(gs)\n")
    heal = src.index("\n                _grid_reattach_stranded_lots(gs, pair)\n")
    filled = src.index(
        'grids = gs["grids"]; mid_idx = gs["mid_idx"]; filled = gs["filled"]',
        heal)
    assert norm < heal < filled, "heal must run before the buy/sell paths"


if __name__ == "__main__":
    test_cell_has_lot_sees_a_json_restored_string_key()
    test_normalize_filled_makes_a_restored_book_match_the_cells()
    test_int_and_string_twin_of_one_cell_keeps_the_newest_lot()
    test_stranded_lot_is_reattached_with_its_own_sell_line()
    test_reattached_lot_without_a_line_gets_five_x_its_own_spacing()
    test_grid_loop_normalizes_and_heals_before_any_buy_or_sell()
    print("ALL TESTS PASS")

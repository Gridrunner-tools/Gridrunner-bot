"""Owner rule (2026-12-05): a held lot's entry price and its sell point NEVER move.

The ladder shifts underneath the positions; the positions do not move with it.
The weighted-average merge/remap path must not exist at all.
"""
import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import main  # noqa: E402


def _gs():
    grids = [100.0, 105.0, 110.0, 115.0, 120.0, 125.0, 130.0]
    return {
        "grids": list(grids),
        "mid_idx": 3,
        "filled": {1: {"price": 104.0, "amount": 1.0},
                   3: {"price": 112.0, "amount": 2.0}},
    }


def test_downward_shift_never_moves_a_sell_point():
    gs = _gs()
    before = {idx: gs["grids"][idx + 1] for idx in gs["filled"]}
    before_entries = {idx: lot["price"] for idx, lot in gs["filled"].items()}

    delta = main._grid_extend_down(gs, 90.0)

    assert delta > 0, "price below the ladder must add buy levels"
    # every original level is still present at its exact price
    for lvl in [100.0, 105.0, 110.0, 115.0, 120.0, 125.0, 130.0]:
        assert lvl in gs["grids"], lvl
    # entries untouched, sell levels untouched (only the index labels moved)
    for old_idx, lot in before_entries.items():
        new_idx = old_idx + delta
        assert gs["filled"][new_idx]["price"] == lot
        assert gs["grids"][new_idx + 1] == before[old_idx], (
            f"lot {old_idx} sell point moved from {before[old_idx]} "
            f"to {gs['grids'][new_idx + 1]}")
    # the new price now sits inside the ladder
    assert gs["grids"][0] <= 90.0


def test_downward_shift_buys_below_and_keeps_the_sell_zone():
    gs = _gs()
    old_mid = gs["mid_idx"]
    old_sell_floor = gs["grids"][old_mid + 1]
    delta = main._grid_extend_down(gs, 95.0)
    assert gs["mid_idx"] == old_mid + delta
    assert gs["grids"][gs["mid_idx"] + 1] == old_sell_floor


def test_upward_shift_keeps_every_existing_index():
    gs = _gs()
    before = list(gs["grids"])
    added = main._grid_extend_up(gs, 150.0)
    assert added > 0
    assert gs["grids"][:len(before)] == before
    assert gs["filled"][1]["price"] == 104.0
    assert gs["grids"][2] == 110.0


def test_shift_is_idempotent_when_price_is_inside():
    gs = _gs()
    assert main._grid_extend_down(gs, 108.0) == 0
    assert main._grid_extend_up(gs, 108.0) == 0


def test_weighted_average_path_is_gone():
    src = open(os.path.join(HERE, "main.py")).read()
    for name in ("_grid_merge_filled", "_grid_remap_filled"):
        assert name not in src, f"{name} must not exist"


def test_sell_pass_requires_the_lots_own_level_and_a_profit():
    src = open(os.path.join(HERE, "main.py")).read()
    # the permanent sell point gates the sell, and the entry guard stays ahead of it
    assert "_lot_sell_price(_lot, spread)" in src
    assert "if price <= buy_price:" in src


def test_positions_rekey_with_the_ladder():
    positions = [{"price": 104.0, "amount": 1.0, "grid": 1, "strategy": "Grid"},
                 {"price": 9.0, "amount": 1.0, "grid": 0, "strategy": "AI"}]
    main._grid_shift_positions(positions, 3)
    assert positions[0]["grid"] == 4
    assert positions[1]["grid"] == 0, "non-grid positions must not be touched"




# ── Owner rule 2026-12-05: sell zones sit 5x the buy spacing, forever ──────

def test_sell_point_is_five_times_the_buy_spacing_above_entry():
    lot = {"price": 100.0, "amount": 1.0}
    assert abs(main._lot_sell_price(lot, 0.05) - 125.0) < 1e-9


def test_sell_points_survive_every_shift_and_new_grid():
    """A crash makes the bot build grid after grid. No sell point may move."""
    gs = {"grids": main._make_grids(100.0, 0.05, 5), "mid_idx": 3,
          "filled": {1: {"price": 96.0, "amount": 1.0}}}
    base_sell = main._lot_sell_price(gs["filled"][1], 0.05)
    assert abs(base_sell - 96.0 * 1.25) < 1e-9

    main._grid_extend_down(gs, 80.0)          # first crash, new grid
    assert abs(main._lot_sell_price({"price": 96.0}, 0.05) - base_sell) < 1e-9

    main._grid_extend_down(gs, 55.0)          # second crash, another grid
    assert abs(main._lot_sell_price({"price": 96.0}, 0.05) - base_sell) < 1e-9
    assert abs(main._lot_sell_price({"price": 80.0}, 0.05) - 100.0) < 1e-9
    assert abs(main._lot_sell_price({"price": 55.0}, 0.05) - 68.75) < 1e-9
    # the held lot is still there and still priced at its original entry
    assert all(lot["price"] == 96.0 for lot in gs["filled"].values())


def test_sell_point_never_below_entry():
    for entry in (10.0, 43_238.0, 79_779.40):
        for spread in (0.01, 0.05, 0.10):
            lot = {"price": entry, "amount": 1.0}
            assert main._lot_sell_price(lot, spread) > entry


def test_grid_loop_selects_lots_by_their_own_sell_point():
    src = open(os.path.join(HERE, "main.py")).read()
    assert "SELL_SPACING_MULT = 5.0" in src
    assert "if price >= _lot_sell_price(_lot, spread)" in src

if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("ok", fn.__name__)
    print(f"{len(fns)} passed")

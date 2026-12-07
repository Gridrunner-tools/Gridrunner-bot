"""Owner decision, 2026-12-05: one grid, 5 buy rungs, 5 sell rungs spaced 5x
further apart than the buys.

    "This will be starting a fresh grid. I want the same number of rungs. An
     initial, 5 buys and 5 sells..the sells spaced 5x further apart than the
     buys"

The sell rungs are the sell points. A downward shift extends the buy side
only - every original sell point is byte-identical afterwards - and the grid it
adds stacks its own five sell rungs ABOVE them (SPEC_stacked_sells.md,
2026-12-07). An upward shift past the top sell point starts a clean grid at the
new price. Nothing ever sells below a lot's own entry.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import main  # noqa: E402


def _gs(price=100.0, spread=0.05, levels=5, lots=None):
    grids = main._make_grids(price, spread, levels)
    mid = main._grid_mid_idx(levels)
    return {"grids": list(grids), "mid_idx": mid, "filled": dict(lots or {}),
            "sell_points": list(grids[mid + 1:]), "levels": levels,
            "spread": spread, "price": price}


def _buy_spacing(price, spread, levels):
    return price * spread * 2 / levels


# ── the grid the owner asked for ────────────────────────────────────────────

def test_fresh_grid_is_five_buys_and_five_sells():
    levels, price, spread = 9, 43_238.0, 0.05
    gs = _gs(price, spread, levels)
    sells = gs["sell_points"]
    assert len(sells) == 5, sells
    s = _buy_spacing(price, spread, levels)
    for a, b in zip(sells, sells[1:]):
        assert abs((b - a) - 5 * s) < 1e-3, (a, b, 5 * s)
    # five buy rungs sit below the price, at the unchanged buy spacing
    buys = [g for g in gs["grids"][:gs["mid_idx"] + 1] if g < price]
    assert len(buys) == 5, buys
    for a, b in zip(buys, buys[1:]):
        assert abs((b - a) - s) < 1e-3, (a, b, s)
    # the sell rungs ARE the ladder's sell section, so the dashboard can draw them
    assert gs["grids"][gs["mid_idx"] + 1:] == sells


def test_worked_example_from_the_spec():
    """P = $43,238, 5%, 9 levels -> five sell lines, not 28."""
    gs = _gs(43_238.0, 0.05, 9)
    sells = gs["sell_points"]
    assert len(sells) == 5, sells
    spec = [45_399, 47_801, 50_203, 52_605, 55_007]
    for got, want in zip(sells, spec):
        assert abs(got - want) <= 1.5, (got, want, sells)
    s = _buy_spacing(43_238.0, 0.05, 9)
    for a, b in zip(sells, sells[1:]):
        assert abs((b - a) - 5 * s) < 1e-3


# ── down-shift: extend-only, sell points never move ─────────────────────────

def test_shift_down_leaves_every_original_sell_point_byte_identical():
    gs = _gs(100.0, 0.05, 5, {1: {"price": 96.0, "amount": 1.0},
                              3: {"price": 101.0, "amount": 2.0}})
    before = list(gs["sell_points"])
    assert len(before) == 5

    assert main._grid_extend_down(gs, 80.0) > 0
    assert [p for p in gs["sell_points"] if p in before] == before

    main._grid_extend_down(gs, 55.0)
    main._grid_extend_down(gs, 30.0)
    for p in before:
        assert p in gs["sell_points"], p
    # same prices, same order, still the original floats
    assert [p for p in gs["sell_points"] if p in before] == before
    # and no held lot was re-priced
    assert sorted(l["price"] for l in gs["filled"].values()) == [96.0, 101.0]


def test_shift_adds_buy_rungs_strictly_below_the_lowest_buy():
    gs = _gs(100.0, 0.05, 5, {1: {"price": 96.0, "amount": 1.0}})
    lowest = gs["grids"][0]
    delta = main._grid_extend_down(gs, 80.0)
    assert delta > 0
    assert gs["grids"][delta] == lowest, "the old ladder must not move"
    assert all(g < lowest for g in gs["grids"][:delta])
    # the new rungs are a grid's worth, at the same buy spacing
    assert delta == main._grid_mid_idx(5) + 1, delta
    # index bookkeeping kept the held lot on its own rung
    assert gs["filled"][1 + delta]["price"] == 96.0


def test_shift_down_is_idempotent_while_the_price_is_inside():
    gs = _gs(100.0, 0.05, 5)
    main._grid_extend_down(gs, 80.0)
    assert main._grid_extend_down(gs, 85.0) == 0


def test_new_grids_stack_their_sell_points_above_the_original_zone():
    gs = _gs(100.0, 0.05, 5, {1: {"price": 96.0, "amount": 1.0}})
    original = list(gs["sell_points"])
    main._grid_extend_down(gs, 80.0)
    pts = gs["sell_points"]
    assert pts == sorted(pts), "sell points are a sorted set of prices"
    assert len(pts) == 10, pts
    # every original line is untouched, and the new grid's five sit ABOVE them
    # (SPEC_stacked_sells.md: a shift down adds buys only)
    assert pts[:5] == original, pts
    assert all(p > original[-1] for p in pts[5:]), pts
    # a lot bought on the new grid takes the first rung of its own block
    s_new = main._grid_buy_spacing_for_rung(gs, 0)
    block = main._grid_sell_blocks(gs)[0]
    assert abs(block["step"] - 5 * s_new) < 1e-3, (block, s_new)
    assert main._grid_sell_price_for_fill(gs, 0, 79.2) == round(block["start"], 2)


# ── up-shift: a clean grid at the new price ─────────────────────────────────

def test_up_shift_builds_a_fresh_ladder_at_the_new_price():
    gs = _gs(100.0, 0.05, 5, {1: {"price": 96.0, "amount": 1.0}})
    old_points = list(gs["sell_points"])
    main._grid_fresh_at(gs, 160.0)
    main._grid_detach_lots(gs, [])

    new_price = 160.0
    assert gs["grids"] == main._make_grids(new_price, 0.05, 5), gs["grids"]
    assert gs["mid_idx"] == main._grid_mid_idx(5)
    s = _buy_spacing(new_price, 0.05, 5)
    sells = gs["grids"][gs["mid_idx"] + 1:]
    assert len(sells) == 5, sells
    for a, b in zip(sells, sells[1:]):
        assert abs((b - a) - 5 * s) < 1e-3
    buys = [g for g in gs["grids"][:gs["mid_idx"] + 1] if g < new_price]
    assert len(buys) == 3, buys   # levels=5: 3 buy rungs under the price, 1 at/above
    # a lot still held keeps its own entry AND its original sell point
    assert list(gs["filled"].values())[0]["price"] == 96.0
    for p in old_points:
        assert p in gs["sell_points"], p
    # its key is detached, so it cannot block a new buy rung
    assert all(k <= main.LOT_KEY_OFFSET for k in gs["filled"]), gs["filled"]


def test_up_shift_on_a_flat_book_leaves_only_the_new_lines():
    gs = _gs(100.0, 0.05, 5)
    main._grid_fresh_at(gs, 160.0)
    assert len(gs["sell_points"]) == 5, gs["sell_points"]


# ── the sell rule ───────────────────────────────────────────────────────────

def test_a_lot_sells_at_its_own_sell_price_only():
    gs = _gs(100.0, 0.05, 5, {0: {"price": 96.0, "amount": 1.0},
                              1: {"price": 99.0, "amount": 1.0}})
    for idx, lot in gs["filled"].items():
        lot["sell_price"] = main._grid_sell_price_for_fill(gs, idx, lot["price"])
    l0 = gs["filled"][0]["sell_price"]
    l1 = gs["filled"][1]["sell_price"]
    assert l0 != l1, "two lots with different entries must not share a line"
    assert main._sellable_lots(gs["filled"], l0 - 0.01) == set()
    assert main._sellable_lots(gs["filled"], l0) == {0}
    assert main._sellable_lots(gs["filled"], l1) == {0, 1}


def test_no_lot_sells_below_its_own_entry():
    lot = {0: {"price": 110.0, "amount": 1.0, "sell_price": 115.0}}
    assert main._sellable_lots(lot, 105.0) == set()
    assert main._sellable_lots(lot, 114.0) == set()
    assert main._sellable_lots(lot, 115.0) == {0}
    for entry in (10.0, 43_238.0, 79_779.40):
        for spread in (0.01, 0.05, 0.10):
            gs = _gs(entry, spread, 9)
            line = main._grid_sell_price_for_fill(gs, 0, entry)
            assert line > entry, (entry, spread, line)


def test_sell_points_never_equal_the_number_of_held_lots():
    lots = {i: {"price": 100.0 - i, "amount": 1.0} for i in range(8)}
    gs = _gs(100.0, 0.05, 5, lots)
    assert len(gs["sell_points"]) == 5 != len(gs["filled"])


def test_grid_loop_selects_lots_by_their_own_sell_line():
    src = open(os.path.join(HERE, "main.py")).read()
    assert "SELL_SPACING_MULT = 5.0" in src
    assert "SELL_RUNG_COUNT = 5" in src
    assert "_sellable_lots(filled, price)" in src
    assert "_sell_point_for_entry" not in src, "the shared sell-point pool is gone"
    assert "if price <= buy_price:" in src


def test_weighted_average_path_is_gone():
    src = open(os.path.join(HERE, "main.py")).read()
    for name in ("_grid_merge_filled", "_grid_remap_filled", "_lot_sell_price"):
        assert name not in src, f"{name} must not exist"


def test_positions_rekey_with_the_ladder():
    positions = [{"price": 104.0, "amount": 1.0, "grid": 1, "strategy": "Grid"},
                 {"price": 9.0, "amount": 1.0, "grid": 0, "strategy": "AI"}]
    main._grid_shift_positions(positions, 3)
    assert positions[0]["grid"] == 4
    assert positions[1]["grid"] == 0, "non-grid positions must not be touched"


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("ok", fn.__name__)
    print(f"{len(fns)} passed")

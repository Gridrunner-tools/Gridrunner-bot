"""SPEC_stacked_sells.md - sells stack upward; a shift down adds buys only.

Owner (2026-12-07): "Once it shifts down because the price drops it makes
another grid but only buy rungs, and each new grid's sell levels start above
the original grid" ... "Instead of taking less profit buying those big dips, I
want more profit on a big dip."

Grid 1 is untouched: 5 buy rungs below the anchor, 5 sell rungs 5x the buy
spacing above it, and every lot's own line at `entry + 5 x grid 1's spacing`.

Every grid a down-shift adds is BUYS ONLY. Its sell block stacks on top:

    first rung = highest sell line already in the ladder + 5 x its own spacing
    then 5 x its own spacing apart, five rungs

and each lot filled in that grid takes the next free rung of that block, in
fill order, one lot per line, written once at fill and never moved. No sell
line is ever created below the original grid's sell zone.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import main  # noqa: E402

# ── the spec's own live numbers (2026-12-07) ───────────────────────────────
LEVELS = 8
GRID1_ANCHOR = 47_822.31
GRID1_SPACING = 607.97
GRID1_BUYS = [45_390.43, 45_998.40, 46_606.37, 47_214.34, 47_822.31]
GRID1_SELLS = [50_254.18, 53_294.03, 56_333.88, 59_373.73, 62_413.58]

GRID2_ANCHOR = 44_782.00
GRID2_SPACING = 608.00
GRID2_BUYS = [42_350.00, 42_958.00, 43_566.00, 44_174.00, 44_782.00]
GRID2_SELLS = [65_453.43, 68_493.28, 71_533.13, 74_572.98, 77_612.83]


def _spread_for(anchor, spacing, levels=LEVELS):
    """The spread that makes `anchor` carry `spacing` (levels=8 puts the grid's
    anchor exactly on its price, so the two definitions of its spacing agree)."""
    return spacing * levels / (anchor * 2)


def _gs(price=GRID1_ANCHOR, spacing=GRID1_SPACING, levels=LEVELS, lots=None):
    spread = _spread_for(price, spacing, levels)
    grids = list(main._make_grids(price, spread, levels))
    mid = main._grid_mid_idx(levels)
    return {"grids": grids, "mid_idx": mid, "filled": dict(lots or {}),
            "sell_points": list(grids[mid + 1:]), "levels": levels,
            "spread": spread, "price": price}


def _fill(gs, idx, price, amount=0.001):
    """A buy on rung `idx` at `price`, exactly as run_grid writes it."""
    line = main._grid_sell_price_for_fill(gs, idx, price)
    gs["filled"][idx] = {"price": price, "amount": amount, "sell_price": line}
    return line


def _shifted():
    """Grid 1 at the spec's anchor, then the shift to grid 2's price."""
    gs = _gs()
    # the spread the run carried when it shifted (grid 2's own 608 spacing)
    gs["spread"] = _spread_for(GRID2_ANCHOR, GRID2_SPACING)
    delta = main._grid_extend_down(gs, GRID2_ANCHOR)
    assert delta == len(GRID2_BUYS), delta
    return gs


# ── the worked example in the spec ─────────────────────────────────────────

def test_worked_example_grid_1_is_unchanged():
    gs = _gs()
    buys = [round(g, 2) for g in gs["grids"][:gs["mid_idx"] + 1]]
    sells = [round(p, 2) for p in gs["sell_points"]]
    for a, b in zip(buys, GRID1_BUYS):
        assert abs(a - b) <= 0.02, (buys, GRID1_BUYS)
    for a, b in zip(sells, GRID1_SELLS):
        assert abs(a - b) <= 0.02, (sells, GRID1_SELLS)
    assert len(sells) == main.SELL_RUNG_COUNT, sells


def test_worked_example_shift_down_adds_buys_only():
    gs = _shifted()
    delta = len(GRID2_BUYS)
    new_buys = [round(g, 2) for g in gs["grids"][:delta]]
    for a, b in zip(new_buys, GRID2_BUYS):
        assert abs(a - b) <= 0.02, (new_buys, GRID2_BUYS)
    # every original rung is still in place, untouched
    assert gs["grids"][delta:] == _gs()["grids"]
    # and the buy side is all that grew: nothing new above the old lowest buy
    assert all(g < GRID1_BUYS[0] for g in gs["grids"][:delta])


def test_worked_example_grid_2_sells_stack_above_grid_1():
    gs = _shifted()
    block = main._grid_sell_blocks(gs)[0]
    # first rung = highest existing sell line + 5 x that grid's own spacing
    assert abs(block["start"] - GRID2_SELLS[0]) <= 1.0, block
    assert abs(block["step"] - 5 * GRID2_SPACING) <= 0.5, block
    rungs = main._grid_block_rungs(block)
    for a, b in zip(rungs, GRID2_SELLS):
        assert abs(a - b) <= 1.0, (rungs, GRID2_SELLS)
    for a, b in zip(rungs, rungs[1:]):
        assert abs((b - a) - 5 * GRID2_SPACING) <= 0.5, rungs
    # the ladder's display list carries them, all above the original zone
    assert all(p in gs["sell_points"] for p in rungs), gs["sell_points"]
    assert min(rungs) > max(GRID1_SELLS)


def test_worked_example_a_dip_lot_exits_above_the_original_grid():
    gs = _shifted()
    # a lot filled on grid 2's top buy rung (44,782) ...
    line = _fill(gs, 4, GRID2_ANCHOR)
    # ... exits at 65,453.43, NOT at grid 1's 47,822 anchor
    assert abs(line - GRID2_SELLS[0]) <= 1.0, line
    assert line > max(GRID1_SELLS), line


# ── fill order: the next free rung of the lot's own block ──────────────────

def test_lots_take_the_next_rung_of_their_own_block_in_fill_order():
    gs = _shifted()
    rungs = main._grid_block_rungs(main._grid_sell_blocks(gs)[0])
    got = [_fill(gs, idx, price) for idx, price in
           ((4, 44_782.00), (3, 44_174.00), (2, 43_566.00))]
    for a, b in zip(got, rungs):
        assert abs(a - b) <= 1.0, (got, rungs)
    assert len(set(got)) == len(got), got      # one lot per line, never shared
    assert got == sorted(got), got             # lines only ever move up


def test_a_sold_lots_rung_is_never_handed_to_the_next_lot():
    gs = _shifted()
    first = _fill(gs, 4, 44_782.00)
    del gs["filled"][4]                        # it sold
    second = _fill(gs, 3, 44_174.00)
    assert second > first, (first, second)


# ── the original grid keeps today's per-lot rule ──────────────────────────

def test_grid_1_lots_keep_their_own_entry_plus_5x_spacing():
    gs = _gs()
    for idx, entry in enumerate(GRID1_BUYS):
        line = main._grid_sell_price_for_fill(gs, idx, entry)
        s = main._grid_buy_spacing_for_rung(gs, idx)
        assert abs(line - round(entry + 5 * s, 2)) <= 0.01, (entry, line, s)
        assert line > entry, (entry, line)


def test_grid_1_lots_keep_their_rule_after_a_shift():
    gs = _shifted()
    idx = len(GRID2_BUYS) + 3                  # a grid-1 rung, renumbered
    line = main._grid_sell_price_for_fill(gs, idx, GRID1_BUYS[3])
    s = main._grid_buy_spacing_for_rung(gs, idx)
    assert abs(line - round(GRID1_BUYS[3] + 5 * s, 2)) <= 0.01, (line, s)
    assert line > GRID1_BUYS[3], line


# ── no sell line ever lands below the original grid's sell zone ───────────

def test_no_sell_line_ever_lands_below_the_original_grids_sell_zone():
    gs = _gs()
    original_low, original_high = min(GRID1_SELLS), max(GRID1_SELLS)
    assert len(gs["sell_points"]) == main.SELL_RUNG_COUNT, gs["sell_points"]
    for a, b in zip(gs["sell_points"], GRID1_SELLS):
        assert abs(a - b) <= 0.02, (a, b)
    seen = []
    for drop in (0.94, 0.88, 0.82, 0.76):
        price = GRID1_ANCHOR * drop
        assert main._grid_extend_down(gs, price) > 0, drop
        # nothing new downward: every added rung is under the original buys
        assert all(g < GRID1_BUYS[0] for g in gs["grids"][:gs["mid_idx"] - 4])
        # every rung of every block is above the original sell zone
        blocks = main._grid_sell_blocks(gs)
        for b in blocks:
            for rung in main._grid_block_rungs(b):
                assert rung > original_high, (drop, rung, original_high)
        # a lot on the grid this shift just added
        line = _fill(gs, blocks[0]["lo"], price)
        assert line > original_high, (drop, line, original_high)
        assert line > original_low, (drop, line, original_low)
        if seen:
            assert line > max(seen), (drop, line, seen)
        seen.append(line)
        # the original lines are still exactly where they were
        for p in GRID1_SELLS:
            assert any(abs(q - p) <= 0.02 for q in gs["sell_points"]), (p, gs["sell_points"])
    assert len(seen) >= 3, seen


def test_nothing_sells_below_the_lot_that_owns_the_line():
    gs = _shifted()
    line = _fill(gs, 4, GRID2_ANCHOR)
    assert main._sellable_lots(gs["filled"], line - 0.01) == set()
    assert main._sellable_lots(gs["filled"], line) == {4}


# ── the ladder display and the snapshot ───────────────────────────────────

def test_the_dashboard_ladder_shows_the_stacked_sells():
    gs = _shifted()
    stacked = main._grid_block_rungs(main._grid_sell_blocks(gs)[0])
    assert all(p in gs["sell_points"] for p in stacked), gs["sell_points"]
    src = open(os.path.join(HERE, "main.py"), encoding="utf-8").read()
    assert "grid_sell_points" in src
    assert "SELL (stacked)" in src, "the ladder must draw the stacked rungs"


def test_the_stacked_blocks_survive_a_snapshot_round_trip():
    gs = _shifted()
    first = _fill(gs, 4, GRID2_ANCHOR)
    saved = json.loads(json.dumps({"grid_pairs": {"BTC/USDC": gs}}))
    restored = saved["grid_pairs"]["BTC/USDC"]
    assert main._grid_block_rungs(main._grid_sell_blocks(restored)[0]) == \
        main._grid_block_rungs(main._grid_sell_blocks(gs)[0])
    # the next fill continues where the block left off, never on a used rung
    nxt = _fill(restored, 3, 44_174.00)
    assert nxt > first, (first, nxt)


def test_a_clean_ladder_drops_the_stacked_blocks():
    gs = _gs()
    main._grid_extend_down(gs, GRID2_ANCHOR)
    assert main._grid_sell_blocks(gs), "the shift must have built a block"
    main._grid_fresh_at(gs, 60_000.0)
    assert main._grid_sell_blocks(gs) == []
    assert len(gs["sell_points"]) == main.SELL_RUNG_COUNT, gs["sell_points"]


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("ok", fn.__name__)
    print(f"{len(fns)} passed")

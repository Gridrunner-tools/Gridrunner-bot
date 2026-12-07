"""SPEC_per_lot_sell_5x.md - every buy owns its own sell point, 5x from its
purchase price, forever.

Owner (2026-12-05): "every single buy has its separate and gets its own sell
point which is 5X from that particular purchase point and never moves again.
Each level gets a sell point that is calculated 5X from its purchase price and
never moves again. On a shift the new grid creates new prices completely
separate from the original one."

    sell_price = fill_price + 5 x (buy spacing of the grid that filled it)

written once at fill time, never recomputed, and a lot exits only at its own
line. There is no shared pool of sell points any more.

SPEC_stacked_sells.md (2026-12-07) amends this for grids added by a down-shift
only: those lots take the next rung of that grid's own sell block, stacked
ABOVE every line already in the ladder. Grid 1 keeps the rule above.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import main  # noqa: E402

# The live bot's numbers (2026-12-05 /state).
LIVE_SPREAD = 0.05196256
LIVE_LEVELS = 8
ORIGINAL_ANCHOR = 45_860.39
SHIFT_ANCHOR = 42_596.61

ORIGINAL_BUYS = [43_477.37, 44_073.13, 44_668.88, 45_264.64, 45_860.39]
ORIGINAL_LINES = [46_456.15, 47_051.91, 47_647.66, 48_243.42, 48_839.17]
SHIFT_BUYS = [40_383.18, 40_936.54, 41_489.89, 42_043.25, 42_596.61]


def _gs(anchor=ORIGINAL_ANCHOR, spread=LIVE_SPREAD, levels=LIVE_LEVELS, lots=None):
    grids = list(main._make_grids(anchor, spread, levels))
    mid = main._grid_mid_idx(levels)
    return {"grids": grids, "mid_idx": mid, "filled": dict(lots or {}),
            "sell_points": list(grids[mid + 1:]), "levels": levels,
            "spread": spread, "price": anchor}


def _fill(gs, idx, price, amount=0.001):
    """Take a buy at `price` on rung `idx`, exactly as run_grid does."""
    line = main._grid_sell_price_for_fill(gs, idx, price)
    gs["filled"][idx] = {"price": price, "amount": amount, "sell_price": line}
    return line


def _by_price(gs):
    return {round(lot["price"], 4): lot.get("sell_price")
            for lot in gs["filled"].values()}


# ── the spec's own numbers ──────────────────────────────────────────────────

def test_original_grid_lines_match_the_spec():
    gs = _gs()
    for idx, (buy, want) in enumerate(zip(ORIGINAL_BUYS, ORIGINAL_LINES)):
        got = main._grid_sell_price_for_fill(gs, idx, buy)
        assert abs(got - want) <= 0.02, (buy, got, want)


def test_shifted_grid_lots_stack_above_the_original_grid():
    """SPEC_stacked_sells.md (2026-12-07): a grid added by a down-shift sells
    from its own block ABOVE every line already in the ladder, never at its own
    (lower) natural prices."""
    gs = _gs()
    assert main._grid_extend_down(gs, SHIFT_ANCHOR) == len(SHIFT_BUYS)
    block = main._grid_sell_blocks(gs)[0]
    top_original = max(gs["sell_points"][:5])
    assert block["start"] > top_original, (block, top_original)
    s_new = main._grid_buy_spacing_for_rung(gs, 0)
    assert abs(block["step"] - 5 * s_new) < 1e-3, (block, s_new)
    lines = [main._grid_sell_price_for_fill(gs, idx, buy)
             for idx, buy in enumerate(SHIFT_BUYS)]
    for n, line in enumerate(lines):
        assert abs(line - round(block["start"] + n * block["step"], 2)) <= 0.01, (n, line)
        assert line > top_original, (SHIFT_BUYS[n], line, top_original)
    assert lines == sorted(lines) and len(set(lines)) == len(lines), lines


def test_a_lot_on_each_grid_exits_at_its_own_different_line():
    gs = _gs()
    old = _fill(gs, 4, 44_102.76)           # original grid lot
    main._grid_extend_down(gs, SHIFT_ANCHOR)
    new = _fill(gs, 0, 42_532.46)           # shifted grid lot
    assert abs(old - 47_081.54) <= 0.02, old
    assert new > max(gs["sell_points"][:5]), new   # stacked, above grid 1's zone
    assert old != new, "two lots must never share a sell line"


# ── rule 1 + 2: the line belongs to the buy ────────────────────────────────

def test_every_lot_owns_a_line_at_5x_its_own_grids_spacing():
    gs = _gs()
    _fill(gs, 4, 45_860.39)
    _fill(gs, 2, 44_600.00)
    for idx, lot in gs["filled"].items():
        s = main._grid_buy_spacing_for_rung(gs, idx)
        assert abs(lot["sell_price"] - (lot["price"] + 5 * s)) <= 0.01, (idx, lot)
        assert lot["sell_price"] > lot["price"], lot


def test_two_lots_with_different_entries_never_share_a_sell_price():
    gs = _gs()
    _fill(gs, 4, 45_860.39)
    _fill(gs, 3, 45_264.64)
    _fill(gs, 2, 44_668.88)
    lines = [lot["sell_price"] for lot in gs["filled"].values()]
    assert len(set(lines)) == len(lines), lines
    # and each exit only takes its own lot
    for idx, lot in gs["filled"].items():
        reached = main._sellable_lots(gs["filled"], lot["sell_price"])
        lower = {i for i, l in gs["filled"].items()
                 if l["sell_price"] <= lot["sell_price"]}
        assert reached == lower, (idx, reached, lower)
        assert idx in reached


# ── rule 3: each grid is independent ───────────────────────────────────────

def test_shift_down_spacing_comes_from_the_new_anchor_only():
    gs = _gs()
    s_old = main._grid_buy_spacing_for_rung(gs, 4)
    main._grid_extend_down(gs, SHIFT_ANCHOR)
    s_new = main._grid_buy_spacing_for_rung(gs, 0)
    assert abs(s_old - ORIGINAL_ANCHOR * LIVE_SPREAD * 2 / LIVE_LEVELS) < 1e-9
    assert abs(s_new - SHIFT_ANCHOR * LIVE_SPREAD * 2 / LIVE_LEVELS) < 1e-9
    assert abs(s_new - s_old) > 1.0, "the new grid must not inherit the old spacing"
    assert s_new < s_old, "a lower anchor gives a tighter spacing"
    # the original segment keeps its own spacing, untouched
    assert abs(main._grid_buy_spacing_for_rung(gs, 9) - s_old) < 1e-9


# ── rule 4: nothing moves, however many shifts ─────────────────────────────

def test_shift_down_moves_no_rung_and_no_lots_line():
    gs = _gs()
    _fill(gs, 4, 45_860.39)
    _fill(gs, 3, 45_583.71)
    grids_before = list(gs["grids"])
    lines_before = _by_price(gs)

    assert main._grid_extend_down(gs, SHIFT_ANCHOR) > 0
    # every pre-existing rung is byte-identical and still at the top
    delta = len(gs["grids"]) - len(grids_before)
    assert delta > 0
    assert gs["grids"][delta:] == grids_before, "an existing rung moved"
    assert all(g < grids_before[0] for g in gs["grids"][:delta])
    # every held lot keeps its own entry and its own line
    assert _by_price(gs) == lines_before


def test_two_shifts_in_a_row_keep_everything_in_place():
    gs = _gs()
    _fill(gs, 4, 45_860.39)
    _fill(gs, 3, 45_583.71)
    first_lines = _by_price(gs)

    assert main._grid_extend_down(gs, SHIFT_ANCHOR) > 0
    grids_mid = list(gs["grids"])
    _fill(gs, 0, 40_500.00)
    mid_lines = _by_price(gs)

    assert main._grid_extend_down(gs, 39_000.00) > 0
    delta = len(gs["grids"]) - len(grids_mid)
    assert gs["grids"][delta:] == grids_mid, "a rung moved on the second shift"
    now = _by_price(gs)
    for price, line in mid_lines.items():
        assert now[price] == line, (price, line, now[price])
    for price, line in first_lines.items():
        assert now[price] == line, (price, line, now[price])
    # three independent spacings, each from its own anchor
    s0 = main._grid_buy_spacing_for_rung(gs, 0)
    s1 = main._grid_buy_spacing_for_rung(gs, 5)
    s2 = main._grid_buy_spacing_for_rung(gs, 10)
    assert len({round(s0, 6), round(s1, 6), round(s2, 6)}) == 3, (s0, s1, s2)


# ── the line survives ticks and a restart ──────────────────────────────────

def test_sell_price_is_unchanged_after_ticks_and_a_restore():
    gs = _gs()
    _fill(gs, 4, 45_860.39)
    _fill(gs, 3, 45_583.71)
    before = _by_price(gs)

    # many ticks: the exit check never rewrites a line
    for price in (46_000.0, 47_500.0, 48_000.0, 44_000.0, 49_900.0):
        main._sellable_lots(gs["filled"], price)
    main._migrate_lot_sell_lines(gs, "BTC/USDC")
    assert _by_price(gs) == before, "a tick recomputed a lot's sell line"

    # a restart: the snapshot carries the line and the restore keeps it
    saved = json.loads(json.dumps({"grid_pairs": {"BTC/USDC": gs}}))
    restored = saved["grid_pairs"]["BTC/USDC"]
    main._migrate_lot_sell_lines(restored, "BTC/USDC")
    assert _by_price(restored) == before, "a restore recomputed a lot's sell line"


# ── migration of the lots already held ────────────────────────────────────

def test_the_three_open_lots_migrate_to_the_spec_values():
    gs = _gs()
    main._grid_extend_down(gs, SHIFT_ANCHOR)
    gs["filled"] = {9: {"price": 45_860.39, "amount": 0.001259},
                    8: {"price": 45_583.71, "amount": 0.001138},
                    7: {"price": 45_248.86, "amount": 0.001018}}
    main.state["positions"] = [
        {"price": 45_860.39, "amount": 0.001259, "grid": 9, "strategy": "Grid"},
        {"price": 45_583.71, "amount": 0.001138, "grid": 8, "strategy": "Grid"},
        {"price": 45_248.86, "amount": 0.001018, "grid": 7, "strategy": "Grid"},
    ]
    try:
        assert main._migrate_lot_sell_lines(gs, "BTC/USDC") == 3
        got = {round(k, 2): v for k, v in _by_price(gs).items()}
        assert got[45_860.39] == 48_839.17, got
        assert got[45_583.71] == 48_562.49, got
        assert got[45_248.86] == 48_227.64, got
        # the same lines reach the position list the dashboard reads
        lines = {round(p["price"], 2): p.get("sell_price") for p in main.state["positions"]}
        assert lines[45_860.39] == 48_839.17, lines
        # idempotent: a second pass changes nothing and never re-derives
        before = _by_price(gs)
        assert main._migrate_lot_sell_lines(gs, "BTC/USDC") == 0
        assert _by_price(gs) == before
    finally:
        main.state["positions"] = []


# ── no sell at or below a lot's own entry ─────────────────────────────────

def test_no_sell_fires_at_or_below_a_lots_entry_price():
    from test_grid_no_sell_at_loss import _drive_run_grid
    # 100 entry -> its own line is 110.10. Below it: hold. Above it: exit.
    orders, logs = _drive_run_grid([100.0, 102.0, 106.0, 109.5, 110.05, 112.0],
                                   cycles=6)
    errors = [m for m, _lvl in logs if "Grid cycle error" in m]
    assert not errors, "run_grid raised: %r" % errors
    sells = [o for o in orders if o[0] == "sell"]
    assert sells, "a lot above its own line must still exit"
    for _side, price, _amt in sells:
        assert price > 100.0, "sold at or below entry: %r" % (price,)
    assert all(o[1] >= 110.0 for o in sells), sells


def test_a_lot_below_its_own_line_is_held_even_above_entry():
    gs = _gs()
    line = _fill(gs, 4, 45_860.39)
    for price in (45_900.0, 46_500.0, 47_900.0, line - 0.01):
        assert main._sellable_lots(gs["filled"], price) == set(), price
    assert main._sellable_lots(gs["filled"], line) == {4}

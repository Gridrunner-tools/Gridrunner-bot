#!/usr/bin/env python3
"""Spread the entries so the exits spread (owner rule, 2026-12-07).

Live on 2026-12-07 four lots were bought inside a $158 band against a $610.15
rung spacing, so their own 5x sell lines came out four exits inside $158. Two
causes, both pinned here:

1. a base buy at market on every start, even with lots already held;
2. a cell buy firing as soon as price crossed into the cell.

The rule: no base buy while any lot is held, and a new lot opens only at least
one rung spacing below the cheapest lot already held.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import main

LEVELS = 5
SPREAD = 0.05
ANCHOR = 47000.0

# The four entries that actually landed on 2026-12-07, inside one rung.
HISTORICAL_ENTRIES = [47120.72, 47142.87, 47027.73, 47185.49]


def _gs(price=ANCHOR, filled=None, seeded=False):
    grids = main._make_grids(price, SPREAD, LEVELS)
    mid = main._grid_mid_idx(LEVELS)
    return {"grids": grids, "mid_idx": mid, "filled": dict(filled or {}),
            "seeded": seeded, "levels": LEVELS, "spread": SPREAD,
            "price": price, "sell_points": grids[mid + 1:],
            "trailing_sell_active": False, "trailing_high": 0.0,
            "trailing_low": 0.0, "trailing_buy_active": False,
            "dip_occurred": False}


def _open_lot(gs, idx, price):
    """What a grid buy does when the spacing rule lets it through."""
    if not main._grid_entry_spacing_ok(gs, idx, price):
        return False
    line = main._grid_sell_price_for_fill(gs, idx, price)
    gs["filled"][idx] = {"price": price, "amount": 0.001, "sell_price": line}
    return True


def test_no_base_buy_while_a_lot_is_held():
    """A start with lots in the book restores them and buys nothing."""
    saved = (main.place_order, main.get_balance, main.get_price,
             main.sol_get_balance, main.send_telegram,
             main.state.get("mode"), list(main.state.get("positions") or []),
             main.cfg.get("sol_wallet"), main.state.get("sol_usdc"),
             dict(main.state.get("grid_pairs") or {}))
    orders = []
    main.place_order = lambda *a, **kw: orders.append(a) or True
    main.get_balance = lambda: 100.0
    main.get_price = lambda pair: ANCHOR
    main.sol_get_balance = lambda: 100.0
    main.send_telegram = lambda msg: None
    main.state["mode"] = "cex"
    main.state["positions"] = []
    try:
        # A lot is already in the book, but `seeded` was lost on the way in.
        gs = _gs(filled={2: {"price": 47120.72, "amount": 0.001,
                             "sell_price": 50000.0}})
        main._execute_base_buy_if_needed("BTC/USDC", gs, ANCHOR)
        assert orders == [], orders
        assert gs["seeded"] is True, "a restore path must set seeded"
        assert len(gs["filled"]) == 1, gs["filled"]

        # Flat book: the base buy still seeds the grid exactly once.
        flat = _gs()
        main._execute_base_buy_if_needed("BTC/USDC", flat, ANCHOR)
        assert len(orders) == 1, orders
        assert flat["seeded"] is True
    finally:
        (main.place_order, main.get_balance, main.get_price,
         main.sol_get_balance, main.send_telegram) = saved[:5]
        main.state["mode"] = saved[5]
        main.state["positions"] = saved[6]
        main.cfg["sol_wallet"] = saved[7]
        main.state["sol_usdc"] = saved[8]
        main.state["grid_pairs"] = saved[9]


def test_four_lots_cannot_open_inside_one_rung():
    """The headline: the 2026-12-07 band can only ever hold one entry."""
    gs = _gs()
    spacing = main._grid_buy_spacing_for_rung(gs, 2)
    assert spacing > 500, spacing

    opened = []
    for n, entry in enumerate(HISTORICAL_ENTRIES):
        if _open_lot(gs, 2, entry):
            opened.append(entry)

    assert opened == [HISTORICAL_ENTRIES[0]], opened
    assert len(gs["filled"]) == 1, gs["filled"]

    # Nothing more until price is a full rung below the cheapest lot held.
    lowest = min(v["price"] for v in gs["filled"].values())
    assert main._grid_entry_spacing_ok(gs, 2, lowest - spacing * 0.5) is False
    assert main._grid_entry_spacing_ok(gs, 1, lowest - spacing) is True
    assert _open_lot(gs, 1, lowest - spacing) is True
    assert len(gs["filled"]) == 2, gs["filled"]


def test_many_cells_crossing_in_one_tick_open_one_lot():
    """Adjacent cells crossing at the same price cannot each buy."""
    gs = _gs(filled={2: {"price": 47120.72, "amount": 0.001,
                         "sell_price": 50000.0}})
    price = 47027.73                      # inside the same rung as the held lot
    bought = [i for i in range(gs["mid_idx"] + 1) if _open_lot(gs, i, price)]
    assert bought == [], bought

    # A full rung lower, every crossed cell still buys at most one lot: the
    # first fill becomes the cheapest lot and blocks the rest.
    price = 46100.0
    bought = [i for i in range(gs["mid_idx"] + 1) if _open_lot(gs, i, price)]
    assert len(bought) == 1, bought


def test_sell_lines_of_spread_entries_come_out_in_steps():
    gs = _gs()
    spacing = main._grid_buy_spacing_for_rung(gs, 2)
    assert _open_lot(gs, 2, 47120.72) is True
    assert _open_lot(gs, 1, 47120.72 - spacing) is True
    lines = sorted(v["sell_price"] for v in gs["filled"].values())
    assert len(lines) == 2, lines
    # Each lot keeps its own 5x line (unchanged) ...
    for lot in gs["filled"].values():
        assert lot["sell_price"] > lot["price"], lot
    # ... and the two exits are more than a rung apart, not $158 apart.
    assert lines[1] - lines[0] > spacing, (lines, spacing)


def test_phantom_drop_keeps_seeded():
    """After a phantom drop the pair must still not buy a base lot."""
    saved_pairs = dict(main.state.get("grid_pairs") or {})
    saved_pos = list(main.state.get("positions") or [])
    gs = _gs(filled={main.LOT_KEY_OFFSET: {"price": 47120.72, "amount": 0.001,
                                           "sell_price": 50000.0}})
    gs["seeded"] = False                  # proves the reconcile sets it
    main.state["grid_pairs"] = {"BTC/USDC": gs}
    main.state["positions"] = [
        {"price": 47120.72, "amount": 0.001, "grid": main.LOT_KEY_OFFSET,
         "sell_price": 50000.0, "strategy": "Grid"},
        {"price": 47150.00, "amount": 0.0005, "grid": 1,
         "sell_price": 50000.0, "strategy": "Grid"},
    ]
    try:
        dropped = main._reconcile_restored_lots(main.state["positions"], 0.001)
        assert dropped >= 1, dropped
        assert gs["seeded"] is True, "a phantom drop must keep seeded set"
    finally:
        main.state["grid_pairs"] = saved_pairs
        main.state["positions"] = saved_pos


def test_a_full_restore_sets_seeded():
    saved = (dict(main.state.get("grid_pairs") or {}), list(main.state.get("positions") or []),
             main._PERSIST_ENABLED, dict(main._restore_cache),
             os.environ.get("STATE_FILE"), os.environ.get("DATABASE_URL"))
    gs = _gs(filled={"2": {"price": 47120.72, "amount": 0.001,
                           "sell_price": 50000.0}})
    gs["seeded"] = False
    payload = {"saved_at": time.time(),
               "positions": [{"price": 47120.72, "amount": 0.001, "grid": 2,
                              "sell_price": 50000.0, "strategy": "Grid"}],
               "grid_pairs": {"BTC/USDC": gs}, "trades": [], "pnl": 0.0,
               "daily_pnl": 0.0, "compound_profit": 0.0, "partial_positions": {}}
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump(payload, f)
    f.close()
    os.environ["STATE_FILE"] = f.name
    os.environ.pop("DATABASE_URL", None)
    main._PERSIST_ENABLED = True
    main._restore_cache.clear()
    main._restore_cache.update({"loaded": False, "snap": None, "applied": set()})
    try:
        main._bootstrap_state()
        restored = (main.state.get("grid_pairs") or {}).get("BTC/USDC") or {}
        assert restored.get("filled"), restored
        assert restored.get("seeded") is True, "a full restore must set seeded"
    finally:
        main.state["grid_pairs"] = saved[0]
        main.state["positions"] = saved[1]
        main._PERSIST_ENABLED = saved[2]
        main._restore_cache.clear()
        main._restore_cache.update(saved[3])
        if saved[4] is None:
            os.environ.pop("STATE_FILE", None)
        else:
            os.environ["STATE_FILE"] = saved[4]
        if saved[5] is not None:
            os.environ["DATABASE_URL"] = saved[5]
        os.unlink(f.name)


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("ok", fn.__name__)
    print("%d passed" % len(fns))

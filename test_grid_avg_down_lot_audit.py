#!/usr/bin/env python3
"""
Audit: the averaging-down / multi-lot path in run_grid (main @ d315894).

Owner's model (2026-10-25 onward): he has ~30 open positions stacked on the way
down and believes each one will sell at a profit on the way back up. This suite
pins what the code ACTUALLY guarantees, so the gap is visible instead of assumed.

Findings pinned here (all against the real run_grid(), no code changed):

  1. There is NO separate averaging-down code path in the grid. `avg_down_*` is
     read only by the AI risk engine; every grid buy (base buy, per-level buy,
     drop-through recovery, upward gap-fill) writes {price, amount} into the SAME
     `filled` dict, and the ONE grid sell compares against
     `filled[buy_idx]["price"]`. So every lot, however it was bought, does route
     through the #154 `price <= buy_price` HOLDING guard. Nothing bypasses it.

  2. Each lot carries its own entry price only UNTIL the grid re-centres. On a
     re-center every lot is remapped onto the new grid by price
     (_grid_remap_filled) and lots that land in the same cell are MERGED into a
     single price-weighted AVERAGE basis. The individual entries are then gone
     from `filled`, while `state["positions"]` keeps one row per original buy at
     its own price - which is why the dashboard can show ~30 "positions" while
     the engine holds far fewer lots, and why a merged lot can sell below the
     entry of its most expensive constituent and still book a "profit".

  3. There is no per-lot sell line. One global trailing take-profit fires, and
     _grid_sell_indices() hands back exactly ONE lot per tick. If that lot is
     under water the HOLDING branch `break`s out of the whole loop, so deeper
     lots that ARE in profit are not even considered on that tick - they wait for
     the top lot's basis, tick after tick.

The static tests guard the structure; the behavioural tests drive the REAL
run_grid() over a scripted price feed with a mocked order router.
"""
import sys
import types

# Ensure requests module is mocked for clean imports
sys.modules.setdefault("requests", types.SimpleNamespace())


def _run_grid_body():
    import main
    src = open(main.__file__, encoding="utf-8").read()
    start = src.index("def run_grid(")
    end = src.index("def run_scalp(")
    return src, src[start:end]


# ─────────────────────────── static / structural ───────────────────────────

def test_no_separate_avg_down_path_in_the_grid():
    """avg_down_* is AI-only config: the grid has no second stacking code path."""
    _, body = _run_grid_body()
    assert "avg_down" not in body, \
        "run_grid must not read avg_down_* - the grid has one buy/sell path only"


def test_every_grid_buy_site_records_its_own_entry_price():
    """All four buy sites (base, per-level, recovery, upward gap-fill) stamp the
    price they actually filled at into the same `filled` dict."""
    src, body = _run_grid_body()
    base_buy = src[src.index("def _execute_base_buy_if_needed("):src.index("def run_grid(")]
    assert 'gs["filled"][cell] = {"price": price, "amount": base_amt}' in base_buy, \
        "the base buy must record its own entry price"
    in_grid = [ln.strip() for ln in body.splitlines()
               if '""' not in ln and '"price":price' in "".join(ln.split())
               and '"amount"' in ln and ln.strip().startswith("filled[")]
    assert len(in_grid) == 3, \
        "expected 3 in-loop buy sites stamping their own price, found %d: %r" % (len(in_grid), in_grid)


def test_grid_has_one_sell_and_it_reads_the_lots_own_entry():
    """The single grid sell must price against filled[buy_idx]['price']."""
    _, body = _run_grid_body()
    sells = [ln for ln in body.splitlines()
             if 'place_order(pair,"sell"' in ln or 'place_order(pair, "sell"' in ln]
    assert len(sells) == 1, "expected exactly one grid sell, found %r" % (sells,)
    assert 'buy_price = filled[buy_idx]["price"]' in body, \
        "the sell must compare against the lot's own recorded entry"
    assert "if price <= buy_price:" in body, "the profit-only guard must still be present"


def test_sell_hands_back_only_one_lot_per_tick():
    """_grid_sell_indices() selects a single tranche - deeper lots are not tried."""
    import main
    filled = {0: {"price": 70.0, "amount": 1.0},
              1: {"price": 72.0, "amount": 1.0},
              2: {"price": 80.0, "amount": 1.0},
              4: {"price": 86.47, "amount": 1.0}}
    for cell in range(0, 6):
        picked = main._grid_sell_indices(filled, cell, 5)
        assert len(picked) <= 1, \
            "cell %d handed back %r - more than one lot per tick" % (cell, picked)
    # The first sell cell deliberately picks the HIGHEST (most expensive) lot,
    # i.e. the one most likely to be under water after a stack-down; every later
    # sell cell picks the LOWEST-index (deepest) lot instead.
    assert main._grid_sell_indices(filled, 4, 5) == [4]
    assert main._grid_sell_indices(filled, 5, 6) == [0]


def test_underwater_lot_breaks_out_of_the_whole_sell_loop():
    """The HOLDING guard `break`s, so one under-water lot stops every other lot."""
    _, body = _run_grid_body()
    lines = body.splitlines()
    # Skip the explanatory comment that also mentions the guard expression.
    guard_i = max(i for i, ln in enumerate(lines)
                  if ln.strip().startswith("if price <= buy_price:"))
    for_i = max(i for i, ln in enumerate(lines[:guard_i])
                if ln.strip().startswith("for buy_idx in"))
    assert guard_i > for_i, "the guard must sit inside the per-lot loop"
    guard_block = "\n".join(lines[guard_i:guard_i + 10])
    assert "break" in guard_block, \
        "the guard must break out of the loop (blocking the other lots), not continue"


# ─────────────────────────── behavioural (real run_grid) ───────────────────────────

class _Clock:
    """Stands in for the time module inside main: no real sleeping."""

    def __init__(self):
        import time as _t
        self._t = _t

    def __getattr__(self, name):
        return getattr(self._t, name)


def _drive_run_grid(prices, cycles=None):
    """Run the real run_grid() over a scripted price feed.

    Returns (orders, logs, filled, positions) where orders is
    (side, price, amount, grid_idx), logs is (msg, level), filled is the final
    per-pair `filled` dict and positions is the final state["positions"] list.
    """
    import main

    pair = "SOL/USDC"
    orders, logs = [], []
    saved_state = dict(main.state)
    saved_cfg = dict(main.cfg)
    saved = (main.get_price, main.place_order, main.get_balance, main.send_telegram,
             main.record_trade, main.seed_history, main.log, main.time)
    script = list(prices)
    cycles = cycles if cycles is not None else len(script)
    clock = _Clock()
    pos = {"i": 0}
    ticks = {"n": 0}
    filled, positions = {}, []

    def fake_get_price(_pair):
        i = min(pos["i"], len(script) - 1)
        pos["i"] += 1
        return script[i]

    def current_price():
        return script[max(0, min(pos["i"] - 1, len(script) - 1))]

    try:
        main.state.clear()
        main.state.update({
            "running": True, "strategy": "grid", "paused": False,
            "pair": pair, "active_pairs": [pair], "grid_pairs": {},
            "positions": [], "pnl": 0.0, "daily_pnl": 0.0, "compound_profit": 0.0,
            "partial_positions": {}, "price_history_pairs": {}, "logs": [],
            "paper_trading": True, "mode": "dex", "strategies": {},
            "config": {"trailing_pct": 0.5, "partial_sell_pct": 50,
                       "base_spread": 0.05, "dynamic_spread": False,
                       "auto_compound": False, "risk_pct": 2, "max_pos": 500,
                       "min_order_usdc": 5, "grid_level_count": 5},
        })
        main.cfg.clear()
        main.cfg.update({
            "trailing_pct": 0.5, "partial_sell_pct": 50, "base_spread": 0.05,
            "dynamic_spread": False, "auto_compound": False, "risk_pct": 2,
            "max_pos": 500, "min_order_usdc": 5, "grid_level_count": 5,
        })

        def _place_order(pair_, side, amount, grid_idx=None, paper=None):
            orders.append((side, current_price(), amount, grid_idx))
            return True

        main.get_price = fake_get_price
        main.place_order = _place_order
        main.get_balance = lambda *a, **k: 1000.0
        main.send_telegram = lambda *a, **k: None
        main.record_trade = lambda *a, **k: None
        main.seed_history = lambda *a, **k: None
        main.log = lambda msg, level="INFO": logs.append((msg, level))

        def _sleep(_secs=0):
            ticks["n"] += 1
            if ticks["n"] >= cycles:
                main.state["running"] = False

        main.time = types.SimpleNamespace(
            time=clock.time, sleep=_sleep, strftime=clock.strftime,
            localtime=clock.localtime, gmtime=clock.gmtime)

        main.run_grid(sid="test")
        filled = dict((main.state["grid_pairs"].get(pair) or {}).get("filled") or {})
        positions = [dict(p) for p in main.state.get("positions", [])]
    finally:
        (main.get_price, main.place_order, main.get_balance, main.send_telegram,
         main.record_trade, main.seed_history, main.log, main.time) = saved
        main.state.clear()
        main.state.update(saved_state)
        main.cfg.clear()
        main.cfg.update(saved_cfg)

    return orders, logs, filled, positions


def _sell_pnls(logs):
    """Every realized PnL the grid logged for a SELL."""
    out = []
    for msg, _lvl in logs:
        if "] SELL " in msg and "PnL $" in msg:
            out.append(float(msg.split("PnL $")[1].split(")")[0]))
    return out


# A stack-down: base buy at 100, add at 80 and 82, then a deep drop to 70.
_STACK_DOWN = [100.0, 100.0, 80.0, 80.0, 82.0, 82.0, 70.0, 70.0]


def test_recenter_merges_distinct_lots_into_one_averaged_basis():
    """Finding 2: lots bought at 100 / 82 / 80 collapse into ONE lot whose basis
    is their weighted average - their own entry prices are no longer in `filled`."""
    orders, logs, filled, positions = _drive_run_grid(_STACK_DOWN)
    errors = [m for m, lvl in logs if "Grid cycle error" in m]
    assert not errors, "run_grid raised: %r" % (errors)

    buys = [o for o in orders if o[0] == "buy"]
    assert len(buys) == 4, "scenario must stack 4 buys, got %r" % (buys,)

    # The engine now holds 2 lots, not 4.
    assert len(filled) == 2, "expected the 3 high lots to merge, filled=%r" % (filled,)

    merged = [v for v in filled.values() if v["price"] > 70.5]
    assert len(merged) == 1, "expected exactly one merged lot above the drop, %r" % (filled,)
    basis = merged[0]["price"]
    assert 80.0 < basis < 100.0, \
        "merged basis %r must be the weighted average of the 80/82/100 buys" % (basis,)
    # No lot still carries the 100 entry, nor the 82 entry: they are gone.
    assert all(abs(v["price"] - 100.0) > 1e-6 for v in filled.values()), \
        "the $100 lot's own entry price must not survive the merge: %r" % (filled,)
    assert all(abs(v["price"] - 82.0) > 1e-6 for v in filled.values()), \
        "the $82 lot's own entry price must not survive the merge: %r" % (filled,)

    # The dashboard list keeps one row per original buy at its own price, so the
    # "number of positions" the owner sees is NOT the number of lots the engine
    # will sell, and several rows now share one grid cell.
    assert [p["price"] for p in positions] == [100.0, 80.0, 82.0, 70.0], positions
    cells = [p["grid"] for p in positions]
    assert len(set(cells)) < len(cells), \
        "several dashboard positions must collapse onto one grid cell: %r" % (cells,)


def test_merged_lot_books_profit_on_the_average_not_on_its_constituents():
    """Finding 2 (consequence): the sell that clears a merged lot is priced
    against the AVERAGE, so a constituent bought far higher exits under water."""
    script = _STACK_DOWN + [86.0, 86.0, 88.0, 89.0, 88.5, 90.0, 89.5, 91.0, 90.5]
    orders, logs, filled, positions = _drive_run_grid(script)
    errors = [m for m, lvl in logs if "Grid cycle error" in m]
    assert not errors, "run_grid raised: %r" % (errors)

    sold = [msg for msg, _l in logs if "] SELL " in msg]
    assert sold, "scenario must produce a realized sell: %r" % (logs[-10:],)
    # Every realized sell is booked as a profit against the lot's recorded basis.
    assert all(p > 0 for p in _sell_pnls(logs)), _sell_pnls(logs)
    # ...yet at least one original buy in the book is still above the sell price:
    # that buy has NOT come back to a profit, it was averaged away.
    sell_prices = [o[1] for o in orders if o[0] == "sell"]
    entries = [p["price"] for p in positions]
    assert any(e > max(sell_prices) for e in entries), \
        "the book should still hold an entry above every realized sell price"


def test_one_underwater_lot_blocks_the_profitable_lots_below_it():
    """Finding 3: at $75.50 the $70 and $72 lots are in profit, but the merged
    $86.47 lot sits on top of the sell selection and HOLDs for everyone."""
    script = _STACK_DOWN + [72.0, 74.0, 76.0, 75.5, 74.0, 76.0, 75.5]
    orders, logs, filled, positions = _drive_run_grid(script)
    errors = [m for m, lvl in logs if "Grid cycle error" in m]
    assert not errors, "run_grid raised: %r" % (errors)

    holds = [m for m, lvl in logs if "HOLDING" in m]
    assert holds, "expected the profit-only guard to hold the under-water lot"
    assert any("level 4" in m for m in holds), holds

    sells = [o for o in orders if o[0] == "sell"]
    assert sells == [], \
        "deeper lots in profit were sold anyway (selection changed): %r" % (sells,)

    # The deeper lots really are in profit at the pullback price.
    assert 75.5 > filled[2]["price"] and 75.5 > filled[3]["price"], filled


def test_profit_only_guard_holds_across_a_full_stack_and_recovery():
    """The #154 guarantee itself is intact: no realized sell is ever booked at or
    below the basis the grid is holding, merged lots included."""
    script = ([100.0, 100.0, 96.0, 96.0, 80.0, 80.0, 82.0, 82.0, 70.0, 70.0]
              + [86.0, 86.0, 88.0, 89.0, 88.5, 90.0, 89.5, 91.0, 90.5, 92.0, 91.0])
    orders, logs, filled, positions = _drive_run_grid(script)
    errors = [m for m, lvl in logs if "Grid cycle error" in m]
    assert not errors, "run_grid raised: %r" % (errors)
    for pnl in _sell_pnls(logs):
        assert pnl > 0, "grid booked a non-profitable sell: %r" % (pnl,)
    assert 'while state["running"] and state["strategy"]=="grid":' in _run_grid_body()[0], \
        "the authoritative grid loop guard must be unchanged"

"""An OLD saved snapshot must still give back every held lot.

`_bootstrap_state()` used to refuse any snapshot older than 3600s, so stopping
the bot for more than an hour threw away every held lot and started a fresh
grid at the current price - the real BTC was orphaned (no entry, no sell point).

Owner-approved direction (2026-12-05): a restart must never drop held lots.
These tests pin it: lots come back at ANY age, with their own entry prices; only
the ladder is allowed to be rebuilt fresh when the snapshot is stale.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import main

STATE_KEYS = ("positions", "grid_pairs", "trades", "pnl", "daily_pnl",
              "compound_profit", "partial_positions")


def _ladder(price=43901.0, spread=0.05, levels=5):
    grids = main._make_grids(price, spread, levels)
    mid = main._grid_mid_idx(levels)
    return {"grids": grids, "mid_idx": mid,
            "filled": {2: {"price": 44000.0, "amount": 0.001}},
            "sell_points": grids[mid + 1:], "levels": levels, "spread": spread,
            "price": price, "seeded": True, "trailing_high": 0.0,
            "trailing_sell_active": False, "trailing_low": 0.0,
            "trailing_buy_active": False, "dip_occurred": False}


def _snapshot(age_seconds, positions, grid_pairs=None):
    payload = {"saved_at": time.time() - age_seconds,
               "positions": positions,
               "grid_pairs": grid_pairs or {},
               "trades": [{"side": "BUY"}], "pnl": 12.5, "daily_pnl": 1.0,
               "compound_profit": 0.0, "partial_positions": {}}
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump(payload, f)
    f.close()
    old = time.time() - age_seconds
    os.utime(f.name, (old, old))
    os.environ["STATE_FILE"] = f.name
    os.environ.pop("DATABASE_URL", None)
    main._PERSIST_ENABLED = True
    main._restore_cache.clear()
    main._restore_cache.update({"loaded": False, "snap": None, "applied": set()})
    return f.name


def _fresh_gs(price=43901.0, spread=0.05, levels=5):
    grids = main._make_grids(price, spread, levels)
    mid = main._grid_mid_idx(levels)
    return {"grids": grids, "mid_idx": mid, "filled": {}, "seeded": False,
            "levels": levels, "spread": spread, "price": price,
            "sell_points": grids[mid + 1:]}


class _Case(object):
    """Save / restore the shared module state around each test."""

    def __enter__(self):
        self.saved_state = {k: main.state.get(k) for k in STATE_KEYS}
        self.saved_flag = main._PERSIST_ENABLED
        self.saved_cache = dict(main._restore_cache)
        self.saved_env = os.environ.get("STATE_FILE")
        return self

    def __exit__(self, *exc):
        for k, v in self.saved_state.items():
            if v is None:
                main.state.pop(k, None)
            else:
                main.state[k] = v
        main._PERSIST_ENABLED = self.saved_flag
        main._restore_cache.clear()
        main._restore_cache.update(self.saved_cache)
        if self.saved_env is None:
            os.environ.pop("STATE_FILE", None)
        else:
            os.environ["STATE_FILE"] = self.saved_env
        return False


LOTS = [
    {"price": 79779.4039, "amount": 0.000063, "grid": 7, "strategy": "Grid"},
    {"price": 53150.10, "amount": 0.0011, "grid": 3, "strategy": "Grid"},
    {"price": 44460.2526, "amount": 0.0009, "grid": 1, "strategy": "Grid"},
]


def test_a_two_hour_old_snapshot_keeps_every_lot():
    with _Case():
        path = _snapshot(7200, [dict(l) for l in LOTS],
                         {"BTC/USDC": _ladder()})
        try:
            main._bootstrap_state()
            held = main.state.get("positions") or []
            assert len(held) == 3, held
            entries = sorted(round(p["price"], 4) for p in held)
            assert entries == [44460.2526, 53150.10, 79779.4039], entries
            amounts = sorted(p["amount"] for p in held)
            assert amounts == [0.000063, 0.0009, 0.0011], amounts
        finally:
            os.unlink(path)


def test_a_stale_ladder_is_not_restored_only_the_lots():
    with _Case():
        path = _snapshot(86400, [dict(l) for l in LOTS],
                         {"BTC/USDC": _ladder()})
        try:
            main._bootstrap_state()
            assert "BTC/USDC" not in (main.state.get("grid_pairs") or {}), \
                main.state.get("grid_pairs")
            assert len(main.state.get("positions") or []) == 3
        finally:
            os.unlink(path)


def test_a_day_old_lot_lands_on_the_fresh_ladder_at_its_own_entry():
    with _Case():
        path = _snapshot(86400, [dict(l) for l in LOTS])
        try:
            main._bootstrap_state()
            gs = _fresh_gs()
            n = main._apply_restore("BTC/USDC", gs)
            assert n == 3, n
            assert gs["seeded"] is True, "a fresh base buy must not land on held lots"
            entries = sorted(round(v["price"], 4) for v in gs["filled"].values())
            assert entries == [44460.2526, 53150.10, 79779.4039], entries
            for lot in gs["filled"].values():
                line = main._sell_point_for_entry(gs["sell_points"], lot["price"])
                if line is not None:
                    assert line > lot["price"], (line, lot["price"])
            keys = {p["grid"] for p in main.state["positions"]}
            assert keys == set(gs["filled"].keys()), (keys, set(gs["filled"]))
        finally:
            os.unlink(path)


def test_a_stale_snapshot_with_no_lots_builds_a_fresh_grid():
    with _Case():
        path = _snapshot(7200, [], {"BTC/USDC": dict(_ladder(), filled={})})
        try:
            before = list(main.state.get("positions") or [])
            main._bootstrap_state()
            assert (main.state.get("positions") or []) == before
            assert "BTC/USDC" not in (main.state.get("grid_pairs") or {}), \
                main.state.get("grid_pairs")
        finally:
            os.unlink(path)


def test_a_fresh_snapshot_still_restores_the_ladder():
    with _Case():
        ladder = _ladder()
        path = _snapshot(300, [dict(LOTS[0])], {"BTC/USDC": ladder})
        try:
            main._bootstrap_state()
            assert "BTC/USDC" in (main.state.get("grid_pairs") or {})
            assert len(main.state["positions"]) == 1
        finally:
            os.unlink(path)


def test_the_filled_book_gives_the_lots_back_if_positions_is_empty():
    """A snapshot that lost its position list still knows every lot it holds."""
    with _Case():
        path = _snapshot(7200, [], {"BTC/USDC": {
            "grids": main._make_grids(43901.0, 0.05, 5), "mid_idx": 3,
            "filled": {"1": {"price": 44000.0, "amount": 0.001},
                       "4": {"price": 60000.0, "amount": 0.002}}}})
        try:
            main._bootstrap_state()
            held = main.state.get("positions") or []
            entries = sorted(p["price"] for p in held)
            assert entries == [44000.0, 60000.0], entries
        finally:
            os.unlink(path)


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("ok", fn.__name__)
    print("%d passed" % len(fns))

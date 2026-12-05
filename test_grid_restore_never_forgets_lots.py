"""A restart must never forget a held lot.

Owner, 2026-12-05: the bot is holding ~30 lots bought between $44,460 and
$79,779. `main.py` kept them in memory only, so a redeploy would have thrown
them away and built a fresh ladder at the current price. These tests pin the
restore path that prevents that.
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import main


def _with_restore(positions):
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump({"positions": positions}, f)
    f.close()
    os.environ["RESTORE_FILE"] = f.name
    main._restore_cache.update({"loaded": False, "snap": None, "applied": set()})
    return f.name


def _fresh_gs(price=43901.0, spread=0.05, levels=5):
    return {"grids": main._make_grids(price, spread, levels), "mid_idx": 3,
            "filled": {}, "seeded": False, "levels": levels, "spread": spread,
            "price": price}


def test_every_lot_comes_back_with_its_own_entry():
    path = _with_restore([
        {"price": 79779.4039, "amount": 0.000063, "strategy": "Grid"},
        {"price": 44460.2526, "amount": 0.0009, "strategy": "Grid"},
    ])
    try:
        gs = _fresh_gs()
        n = main._apply_restore("BTC/USDC", gs)
        assert n == 2, n
        assert len(gs["filled"]) == 2, gs["filled"]
        entries = sorted(lot["price"] for lot in gs["filled"].values())
        assert entries == [44460.2526, 79779.4039], entries
    finally:
        os.unlink(path)


def test_restored_lots_are_never_fused_onto_one_sell_line():
    """The old bug put 23 lots on a single averaged sell price. Never again."""
    path = _with_restore([
        {"price": p, "amount": 0.001, "strategy": "Grid"}
        for p in (79779.40, 70000.00, 60000.00, 50000.00, 44460.25)
    ])
    try:
        gs = _fresh_gs()
        main._apply_restore("BTC/USDC", gs)
        sells = sorted(main._lot_sell_price(l, gs["spread"]) for l in gs["filled"].values())
        assert len(set(round(s, 2) for s in sells)) == 5, sells
    finally:
        os.unlink(path)


def test_restore_blocks_a_fresh_base_buy():
    path = _with_restore([{"price": 50000.0, "amount": 0.001, "strategy": "Grid"}])
    try:
        gs = _fresh_gs()
        main._apply_restore("BTC/USDC", gs)
        assert gs["seeded"] is True
    finally:
        os.unlink(path)


def test_restored_lots_never_sit_below_their_own_entry():
    path = _with_restore([
        {"price": p, "amount": 0.001, "strategy": "Grid"}
        for p in (44460.25, 60000.0, 79779.40)
    ])
    try:
        gs = _fresh_gs()
        main._apply_restore("BTC/USDC", gs)
        for lot in gs["filled"].values():
            assert main._lot_sell_price(lot, gs["spread"]) > lot["price"]
    finally:
        os.unlink(path)


def test_positions_and_filled_stay_in_step():
    path = _with_restore([
        {"price": 50000.0, "amount": 0.001, "strategy": "Grid"},
        {"price": 60000.0, "amount": 0.002, "strategy": "Grid"},
    ])
    try:
        gs = _fresh_gs()
        main._apply_restore("BTC/USDC", gs)
        keys = {p["grid"] for p in main.state["positions"]}
        assert keys == set(gs["filled"].keys()), (keys, set(gs["filled"]))
    finally:
        os.unlink(path)


def test_restore_does_not_run_twice_for_a_pair():
    path = _with_restore([{"price": 50000.0, "amount": 0.001, "strategy": "Grid"}])
    try:
        gs = _fresh_gs()
        assert main._apply_restore("BTC/USDC", gs) == 1
        assert main._apply_restore("BTC/USDC", gs) == 0
    finally:
        os.unlink(path)


def test_no_restore_file_is_harmless():
    os.environ["RESTORE_FILE"] = "/nonexistent/restore.json"
    main._restore_cache.update({"loaded": False, "snap": None, "applied": set()})
    gs = _fresh_gs()
    assert main._apply_restore("BTC/USDC", gs) == 0
    assert gs["filled"] == {}


def test_shipped_restore_file_holds_the_real_lots():
    """The file that ships in the repo must carry the owner's actual positions."""
    path = os.path.join(HERE, "live_restore.json")
    assert os.path.exists(path), "live_restore.json must ship with the repo"
    snap = json.load(open(path))
    lots = snap["positions"]
    assert len(lots) == 30, len(lots)
    cost = sum(l["price"] * l["amount"] for l in lots)
    assert abs(cost - 299.82) < 0.5, cost
    for l in lots:
        assert l["price"] > 0 and l["amount"] > 0


def test_state_store_round_trips():
    import state_store
    f = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
    f.close()
    os.environ["STATE_FILE"] = f.name
    os.environ.pop("DATABASE_URL", None)
    payload = {"grid_pairs": {"BTC/USDC": {"filled": {1: {"price": 79779.4, "amount": 0.001}}}},
               "positions": [{"price": 79779.4, "amount": 0.001, "grid": 1}]}
    assert state_store.save(payload) is True
    back = state_store.load()
    assert back["positions"][0]["price"] == 79779.4, back
    os.unlink(f.name)


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("ok", fn.__name__)
    print(f"{len(fns)} passed")

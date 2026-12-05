"""The owner's "start over": sell what the wallet really holds, then forget it.

Live, 2026-12-05: he sold his BTC, pressed Start, and got SIX lots he no longer
owned - then a seventh buy landed on top of one of them. Three defects:

1. `/kill` emptied `filled` but left `state["positions"]` populated, and
   `_saved_lots()` prefers `positions` - so the snapshot kept every sold lot.
2. The persistence thread re-saved that stale book every 20 seconds.
3. A restored lot did not block its own cell, so a fresh buy overwrote it and
   the old lot could never be sold.

These tests pin `/reset`, `/kill` and the cell guard that fix all three.
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import main

SIX_LOTS = [
    {"price": 45860.39, "amount": 0.0004, "grid": main.LOT_KEY_OFFSET, "sell_price": 48839.17, "strategy": "Grid"},
    {"price": 45583.71, "amount": 0.0004, "grid": main.LOT_KEY_OFFSET - 1, "sell_price": 48562.49, "strategy": "Grid"},
    {"price": 45248.86, "amount": 0.0004, "grid": main.LOT_KEY_OFFSET - 2, "sell_price": 48227.64, "strategy": "Grid"},
    {"price": 44365.33, "amount": 0.0004, "grid": main.LOT_KEY_OFFSET - 3, "sell_price": 47344.11, "strategy": "Grid"},
    {"price": 44102.76, "amount": 0.0004, "grid": main.LOT_KEY_OFFSET - 4, "sell_price": 47000.00, "strategy": "Grid"},
    {"price": 43533.26, "amount": 0.0004, "grid": main.LOT_KEY_OFFSET - 5, "sell_price": 46000.00, "strategy": "Grid"},
]


def _state_file():
    f = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
    f.close()
    return f.name


def _populated_book():
    """The live book as it stood at 15:03 on 2026-12-05: lots in `positions`,
    the same lots in `filled`, both pairs active."""
    main.state["positions"] = [dict(l) for l in SIX_LOTS]
    main.state["partial_positions"] = {"BTC/USDC": {}}
    main.state["grid_pairs"] = {"BTC/USDC": {
        "grids": main._make_grids(43000.0, 0.05, 5),
        "mid_idx": main._grid_mid_idx(5),
        "filled": {l["grid"]: {"price": l["price"], "amount": l["amount"],
                               "sell_price": l["sell_price"]} for l in SIX_LOTS},
        "seeded": True,
    }}
    main.state["active_pairs"] = ["BTC/USDC"]
    main.state["pair"] = "BTC/USDC"
    main.state["running"] = True


def _with_fakes(btc, price=43000.0, sell_ok=True):
    """A wallet holding `btc` wrapped BTC and a recorded order book.

    Returns (orders, restore) - `restore()` must always be called.
    """
    saved = {
        "sol_token_balance": main.sol_token_balance,
        "place_order": main.place_order,
        "get_price": main.get_price,
        "persist": main._PERSIST_ENABLED,
        "env": {k: os.environ.get(k) for k in ("STATE_FILE", "DATABASE_URL", "RESTORE_FILE")},
        "cache": dict(main._restore_cache),
    }
    path = _state_file()
    os.environ["STATE_FILE"] = path
    os.environ.pop("DATABASE_URL", None)
    os.environ["RESTORE_FILE"] = "/nonexistent/restore.json"
    main._restore_cache.update({"loaded": False, "snap": None, "applied": set(),
                                "bootstrapped": False})
    orders = []
    main.sol_token_balance = lambda mint, wallet=None: btc if mint == main.SOL_TOKENS["BTC"] else 0.0
    main.place_order = lambda pair, side, amount, grid_idx=None, paper=None: (
        orders.append((pair, side, amount)) or sell_ok)
    main.get_price = lambda pair: price
    _populated_book()

    def restore():
        main.sol_token_balance = saved["sol_token_balance"]
        main.place_order = saved["place_order"]
        main.get_price = saved["get_price"]
        main._PERSIST_ENABLED = saved["persist"]
        main._restore_cache.update(saved["cache"])
        for k, v in saved["env"].items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        try:
            os.unlink(path)
        except OSError:
            pass
    return orders, restore


def test_reset_sells_the_wallets_real_btc_balance_once():
    orders, restore = _with_fakes(btc=0.001279)
    try:
        res = main.start_over_reset("BTC/USDC")
        assert len(orders) == 1, orders
        assert orders[0] == ("BTC/USDC", "sell", 0.001279), orders
        assert res["ok"] is True
        assert res["sold_btc"] == 0.001279, res
        assert res["sold_usdc_estimate"] == round(0.001279 * 43000.0, 2), res
        assert res["cleared_lots"] == 6, res
    finally:
        restore()


def test_reset_clears_every_recorded_key():
    orders, restore = _with_fakes(btc=0.002)
    try:
        main.start_over_reset("BTC/USDC")
        assert main.state["positions"] == [], main.state["positions"]
        assert main.state["partial_positions"] == {}, main.state["partial_positions"]
        assert main.state["grid_pairs"] == {}, main.state["grid_pairs"]
        assert main.state["active_pairs"] == [], main.state["active_pairs"]
        assert main.state["running"] is False, main.state["running"]
    finally:
        restore()


def test_reset_writes_an_empty_snapshot_and_bootstrap_restores_nothing():
    orders, restore = _with_fakes(btc=0.002)
    try:
        import state_store
        main.start_over_reset("BTC/USDC")
        snap = state_store.load()
        assert snap["positions"] == [], snap.get("positions")
        assert snap["grid_pairs"] == {}, snap.get("grid_pairs")
        # A brand new process bootstrapping from that snapshot must come up empty.
        main._PERSIST_ENABLED = True
        main._restore_cache.update({"loaded": False, "snap": None,
                                    "applied": set(), "bootstrapped": False})
        main._bootstrap_state()
        assert main.state["positions"] == [], main.state["positions"]
        assert main.state["grid_pairs"] == {}, main.state["grid_pairs"]
    finally:
        restore()


def test_reset_skips_the_sell_when_the_wallet_is_empty():
    orders, restore = _with_fakes(btc=0.0)
    try:
        res = main.start_over_reset("BTC/USDC")
        assert orders == [], orders
        assert res["sold_btc"] == 0.0
        assert res["cleared_lots"] == 6
        assert main.state["positions"] == []
    finally:
        restore()


def test_reset_still_clears_the_book_when_the_sell_fails():
    orders, restore = _with_fakes(btc=0.001, sell_ok=False)
    try:
        res = main.start_over_reset("BTC/USDC")
        assert len(orders) == 1, orders
        assert res["sold_btc"] == 0.0, res
        assert main.state["positions"] == []
    finally:
        restore()


def test_kill_clears_positions_and_forces_a_save():
    """The 2026-12-05 resurrection: /kill sold the lots but left `positions`
    populated, so the next Start restored every one of them."""
    src = open(os.path.join(HERE, "main.py")).read()
    start = src.index('if path == "/kill":')
    block = src[start:start + 1200]
    assert "_clear_grid_book()" in block, block
    assert "_persist_state()" in block, block
    assert "_forget_restore_cache()" in block, block
    _populated_book()
    cleared = main._clear_grid_book()
    assert cleared == 6, cleared
    assert main.state["positions"] == []
    assert main.state["grid_pairs"] == {}
    assert main.state["active_pairs"] == []


def test_restored_lot_blocks_its_own_cell():
    grids = main._make_grids(43000.0, 0.05, 5)
    band_price = (grids[2] + grids[3]) / 2.0
    filled = {main.LOT_KEY_OFFSET: {"price": band_price, "amount": 0.001, "sell_price": 0}}
    assert main._cell_has_lot(filled, 2, grids) is True
    assert main._cell_has_lot(filled, 1, grids) is False
    assert main._cell_has_lot(filled, 3, grids) is False
    assert main._cell_has_lot({}, 2, grids) is False
    assert main._cell_has_lot({2: {"price": 1.0}}, 2, grids) is True


def test_restored_lot_is_not_overwritten_by_a_base_buy():
    grids = main._make_grids(43000.0, 0.05, 5)
    price = (grids[2] + grids[3]) / 2.0
    gs = {"grids": grids, "mid_idx": main._grid_mid_idx(5),
          "filled": {main.LOT_KEY_OFFSET: {"price": price, "amount": 0.001,
                                           "sell_price": price * 1.25}},
          "seeded": False, "levels": 5, "spread": 0.05, "price": price,
          "sell_points": grids[main._grid_mid_idx(5) + 1:]}
    orders = []
    saved = (main.place_order, main.sol_get_balance, main.state["mode"],
             main.state["chain"], main.cfg.get("sol_wallet"), main.state["sol_usdc"])
    wallet = main.cfg.get("sol_wallet")
    main.place_order = lambda *a, **kw: orders.append(a) or True
    main.sol_get_balance = lambda: None
    main.state["mode"] = "dex"
    main.state["chain"] = "solana"
    main.cfg["sol_wallet"] = "wallet"
    main.state["sol_usdc"] = 500.0
    try:
        main._execute_base_buy_if_needed("BTC/USDC", gs, price)
        assert orders == [], orders
        assert gs["seeded"] is True, gs["seeded"]
        assert len(gs["filled"]) == 1, gs["filled"]
    finally:
        (main.place_order, main.sol_get_balance, main.state["mode"],
         main.state["chain"], main.state["sol_usdc"]) = (
            saved[0], saved[1], saved[2], saved[3], saved[5])
        main.cfg["sol_wallet"] = wallet


def test_a_cell_indexed_lot_does_not_block_the_base_buy():
    """Only RESTORED lots gained the band guard: the grid's own bookkeeping for
    its own cell is unchanged (a re-armed start still buys at that cell)."""
    grids = main._make_grids(43000.0, 0.05, 5)
    price = (grids[2] + grids[3]) / 2.0
    assert main._restored_lot_in_band({2: {"price": price, "amount": 0.001}}, 2, grids) is False
    assert main._cell_has_lot({2: {"price": price, "amount": 0.001}}, 2, grids) is True


def test_every_grid_buy_path_checks_the_cell():
    src = open(os.path.join(HERE, "main.py")).read()
    assert "if trailing_buy_active and not _cell_has_lot(filled, i, grids) and size > 1:" in src
    assert "if not trailing_buy_active and not _cell_has_lot(filled, i, grids):" in src
    assert src.count("if _cell_has_lot(filled, gap_i, grids):") == 2, src.count(
        "if _cell_has_lot(filled, gap_i, grids):")
    assert 'if _restored_lot_in_band(gs.get("filled") or {}, cell, grids):' in src


def test_sol_get_balance_reports_btc():
    saved = (main.sol_rpc, main.get_price, main.get_price_kraken, main.get_price_coingecko)
    balances = {main.SOL_TOKENS["USDC"]: 300.0, main.SOL_TOKENS["USDT"]: 0.0,
                main.SOL_TOKENS["BTC"]: 0.001279}

    def fake_rpc(method, params):
        if method == "getBalance":
            return {"value": 1_000_000_000}
        if method == "getTokenAccountsByOwner":
            mint = params[1].get("mint")
            amt = balances.get(mint, 0.0)
            return {"value": [{"account": {"data": {"parsed": {"info": {
                "tokenAmount": {"uiAmount": amt}}}}}}]}
        return None

    main.sol_rpc = fake_rpc
    main.get_price = lambda pair: 43000.0
    main.get_price_kraken = lambda pair: 150.0
    main.get_price_coingecko = lambda pair: None
    main.cfg["sol_wallet"] = "wallet"
    try:
        total = main.sol_get_balance()
        btc_usd = round(0.001279 * 43000.0, 2)
        assert main.state["sol_btc"] == 0.001279, main.state["sol_btc"]
        assert main.state["sol_btc_usd"] == btc_usd, main.state["sol_btc_usd"]
        assert total == round(150.0 + 300.0 + btc_usd, 2), total
        assert main.state["sol_balance"] == total
    finally:
        (main.sol_rpc, main.get_price, main.get_price_kraken,
         main.get_price_coingecko) = saved


def test_state_payload_exposes_sol_btc():
    payload = main._state_payload()
    assert "sol_btc" in payload, sorted(payload.keys())
    assert "sol_btc_usd" in payload


def test_reset_endpoint_requires_auth_and_confirmation():
    src = open(os.path.join(HERE, "main.py")).read()
    for anchor in ('if path == "/reset":', 'elif path=="/reset":'):
        start = src.index(anchor)
        block = src[start:start + 400]
        assert "self._auth_or_401()" in block, block
        assert 'confirm' in block, block
        assert "start_over_reset(" in block, block
    assert "def start_over_reset(" in src
    # The sell-at-market distinction is written down where the code lives.
    assert "owner-commanded flatten" in src


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print("ok", fn.__name__)
    print(str(len(fns)) + " passed")

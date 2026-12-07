"""A sold lot must leave the book, and never come back on a restart.

Live bug (2026-12-07 15:16 UTC): a restored lot sold fine, but stayed in
`state["positions"]` while it was gone from `grid_filled`, and was saved
(lots_saved 2). `_grid_detach_lots` re-keys `filled` below LOT_KEY_OFFSET while
the matching `positions` entry keeps its old grid number, so the sell's cleanup
(`p.get("grid") != buy_idx`) never matched it. On the next restore the phantom
came back as a lot the wallet does not hold.

These tests pin the three fixes: the sell cleanup, the detach re-key, and the
restore reconcile against the wallet's real BTC.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import main

STATE_KEYS = ("positions", "grid_pairs", "sol_btc", "pair")


def _keep_state():
    return {k: main.state.get(k) for k in STATE_KEYS}


def _restore_state(saved):
    for k, v in saved.items():
        main.state[k] = v


def _pos(price, amount, grid, strategy="Grid"):
    return {"price": price, "amount": amount, "grid": grid,
            "sell_price": round(price * 1.05, 2), "strategy": strategy}


# ── 1. the sell cleanup ──────────────────────────────────────────────────────

def test_sold_lot_leaves_positions_when_its_key_was_remapped():
    """The live case: `filled` key is LOT_KEY_OFFSET-n, the position still says
    grid 3. Price + amount identify the same lot, so it goes."""
    key = main.LOT_KEY_OFFSET - 0
    positions = [_pos(44365.33, 0.00042, 3), _pos(45000.00, 0.0005, 4)]
    left, gone = main._grid_forget_sold_lot(positions, key, 44365.33, 0.00042)
    assert gone == 1, gone
    assert len(left) == 1, left
    assert left[0]["grid"] == 4, left


def test_sold_lot_leaves_positions_by_key():
    positions = [_pos(44365.33, 0.00042, 3), _pos(45000.00, 0.0005, 4)]
    left, gone = main._grid_forget_sold_lot(positions, 3, 44365.33, 0.00042)
    assert gone == 1 and len(left) == 1 and left[0]["grid"] == 4, (left, gone)


def test_sold_lot_cleanup_drops_only_one_of_two_twins():
    """A sell closes one lot: a twin at the same price and amount stays."""
    positions = [_pos(44000.0, 0.001, 2), _pos(44000.0, 0.001, 5)]
    left, gone = main._grid_forget_sold_lot(positions, 5, 44000.0, 0.001)
    assert gone == 1, gone
    assert len(left) == 1 and left[0]["grid"] == 2, left


def test_sold_lot_cleanup_leaves_a_different_lot_alone():
    positions = [_pos(44000.0, 0.001, 2)]
    left, gone = main._grid_forget_sold_lot(positions, 7, 43000.0, 0.002)
    assert gone == 0 and len(left) == 1, (left, gone)


# ── 2. the detach re-key ─────────────────────────────────────────────────────

def test_detach_lots_rekeys_a_position_whose_key_is_stale():
    """An up-shift detaches the held lots; the position entry must follow its
    lot to the new key or it can never be found (and never be removed)."""
    gs = {"filled": {3: {"price": 44365.33, "amount": 0.00042, "sell_price": 47000.0}}}
    positions = [_pos(44365.33, 0.00042, 99)]      # out of step with `filled`
    remap = main._grid_detach_lots(gs, positions)
    new_key = remap[3]
    assert new_key <= main.LOT_KEY_OFFSET, new_key
    assert positions[0]["grid"] == new_key, positions[0]
    assert list(gs["filled"].keys()) == [new_key], gs["filled"]


def test_detach_lots_still_rekeys_by_key():
    gs = {"filled": {2: {"price": 44000.0, "amount": 0.001, "sell_price": 46000.0}}}
    positions = [_pos(44000.0, 0.001, 2)]
    remap = main._grid_detach_lots(gs, positions)
    assert positions[0]["grid"] == remap[2], positions[0]


def test_detach_lots_ignores_other_strategies():
    gs = {"filled": {2: {"price": 44000.0, "amount": 0.001, "sell_price": 46000.0}}}
    positions = [{"price": 44000.0, "amount": 0.001, "grid": 2, "strategy": "DCA"}]
    main._grid_detach_lots(gs, positions)
    assert positions[0]["grid"] == 2, positions


# ── 3. the restore reconcile ─────────────────────────────────────────────────

def test_reconcile_drops_the_phantom_and_keeps_the_newest_lots():
    """Wallet holds 0.002 BTC; the book claims 0.003. The oldest entry (the
    sold lot, a whole lot at 0.001) is the one the wallet cannot back."""
    saved = _keep_state()
    try:
        main.state["grid_pairs"] = {}
        phantom = _pos(43000.0, 0.001, main.LOT_KEY_OFFSET - 0)
        newest = _pos(45000.0, 0.0005, main.LOT_KEY_OFFSET - 2)
        middle = _pos(44000.0, 0.0005, main.LOT_KEY_OFFSET - 1)
        old = _pos(43500.0, 0.001, main.LOT_KEY_OFFSET - 3)
        main.state["positions"] = [phantom, old, middle, newest]
        dropped = main._reconcile_restored_lots(main.state["positions"], 0.002)
        assert dropped == 1, dropped
        prices = [p["price"] for p in main.state["positions"]]
        assert prices == [43500.0, 44000.0, 45000.0], prices
        assert 43000.0 not in prices, prices
    finally:
        _restore_state(saved)


def test_reconcile_takes_the_dropped_lot_out_of_the_filled_book():
    saved = _keep_state()
    try:
        phantom = _pos(43000.0, 0.0003, main.LOT_KEY_OFFSET - 0)
        kept = _pos(45000.0, 0.0005, main.LOT_KEY_OFFSET - 1)
        gs = {"filled": {main.LOT_KEY_OFFSET - 0: {"price": 43000.0, "amount": 0.0003},
                         main.LOT_KEY_OFFSET - 1: {"price": 45000.0, "amount": 0.0005}}}
        main.state["grid_pairs"] = {"BTC/USDC": gs}
        main.state["positions"] = [phantom, kept]
        dropped = main._reconcile_restored_lots(main.state["positions"], 0.0005, pair="BTC/USDC")
        assert dropped == 1, dropped
        assert list(gs["filled"].keys()) == [main.LOT_KEY_OFFSET - 1], gs["filled"]
    finally:
        _restore_state(saved)


def test_reconcile_keeps_a_book_within_tolerance():
    saved = _keep_state()
    try:
        main.state["grid_pairs"] = {}
        main.state["positions"] = [_pos(44000.0, 0.001, 0), _pos(45000.0, 0.001, 1)]
        assert main._reconcile_restored_lots(main.state["positions"], 0.00199) == 0
        assert len(main.state["positions"]) == 2, main.state["positions"]
    finally:
        _restore_state(saved)


def test_reconcile_keeps_five_real_lots_recorded_before_the_swap_fee():
    """A buy records what it asked for; the wallet receives ~0.3% less. Five
    real lots are 1.5% over the wallet in total, which the old flat 1% budget
    could not cover - the oldest real lot was dropped as a phantom and its
    coins orphaned. The per-lot budget must keep all five."""
    saved = _keep_state()
    try:
        main.state["grid_pairs"] = {}
        amounts = [0.002] * 5
        # The wallet holds 0.3% less than the recorded lots add up to.
        wallet = sum(amounts) * (1.0 - 0.003)
        main.state["positions"] = [
            _pos(43000.0 + i * 500, amt, i) for i, amt in enumerate(amounts)
        ]
        dropped = main._reconcile_restored_lots(main.state["positions"], wallet)
        assert dropped == 0, dropped
        assert len(main.state["positions"]) == 5, main.state["positions"]
    finally:
        _restore_state(saved)


def test_reconcile_judges_nothing_without_a_wallet_balance():
    saved = _keep_state()
    try:
        main.state["grid_pairs"] = {}
        main.state["positions"] = [_pos(44000.0, 0.001, 0)]
        assert main._reconcile_restored_lots(main.state["positions"], 0) == 0
        assert len(main.state["positions"]) == 1, main.state["positions"]
    finally:
        _restore_state(saved)


def test_reconcile_once_waits_for_a_balance_read():
    saved = _keep_state()
    try:
        main._reconcile_state["done"] = False
        main.state["grid_pairs"] = {}
        main.state["positions"] = [_pos(43000.0, 0.0003, 0), _pos(45000.0, 0.0005, 1)]
        main.state["sol_btc"] = 0.0
        assert main._reconcile_lots_once("BTC/USDC") == 0
        assert main._reconcile_state["done"] is False, main._reconcile_state
        main.state["sol_btc"] = 0.0005
        assert main._reconcile_lots_once("BTC/USDC") == 1
        assert main._reconcile_state["done"] is True
        assert len(main.state["positions"]) == 1, main.state["positions"]
    finally:
        main._reconcile_state["done"] = False
        _restore_state(saved)

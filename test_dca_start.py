#!/usr/bin/env python3
"""`/start?strategy=dca` must not crash.

It died with `NameError: name 'pair' is not defined` (main.py ~2429) because
run_dca used `pair` - and `i`, as `grid_idx=i` - without ever defining either.
It crashed before the first order, so DCA could never start.
"""
import os
import sys
import types
from pathlib import Path

sys.modules.setdefault("requests", types.SimpleNamespace())
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import main  # noqa: E402


class _Clock:
    """Stands in for the `time` module: the first sleep ends the loop."""

    def __init__(self, real):
        self._real = real

    def __getattr__(self, name):
        return getattr(self._real, name)

    def sleep(self, _seconds):
        main.state["running"] = False


def test_run_dca_starts_and_buys_without_nameerror():
    keys = ("running", "strategy", "pair", "paused", "mode", "positions",
            "daily_loss", "pnl", "paper_trading", "strategies")
    saved = {k: main.state.get(k) for k in keys}
    orig = (main.get_price, main.get_balance, main.place_order,
            main.record_trade, main.time)
    orders, trades = [], []
    try:
        main.state.update({"running": True, "strategy": "dca",
                           "pair": "BTC/USDC", "paused": False, "mode": "PAPER",
                           "positions": [], "daily_loss": 0, "pnl": 0.0,
                           "paper_trading": True, "strategies": {}})
        main.get_price = lambda pair: 100.0
        main.get_balance = lambda: 1000.0

        def _place(pair, side, amount, grid_idx=None, paper=None):
            orders.append((pair, side, amount))
            return True

        main.place_order = _place
        main.record_trade = lambda *a, **k: trades.append((a, k))
        main.time = _Clock(orig[4])
        main.run_dca()          # NameError: name 'pair' is not defined, before
        assert orders, "DCA placed no order"
        assert orders[0][1] == "buy"
        assert orders[0][0] == "BTC/USDC"
        assert main.state["positions"], "DCA recorded no position"
        assert main.state["positions"][0]["strategy"] == "DCA"
        assert trades and trades[0][0][0] == "DCA-BUY"
    finally:
        (main.get_price, main.get_balance, main.place_order,
         main.record_trade, main.time) = orig
        for k, v in saved.items():
            main.state[k] = v


def test_run_dca_defines_its_own_pair_and_places_no_grid_index():
    src = Path(os.path.join(HERE, "main.py")).read_text()
    start = src.index("def run_dca():")
    body = src[start:src.index("def _make_grids(", start)]
    assert 'pair = state["pair"]' in body
    assert "grid_idx=i" not in body        # `i` was undefined too
    assert "grid_idx=" not in body


if __name__ == "__main__":
    test_run_dca_starts_and_buys_without_nameerror()
    test_run_dca_defines_its_own_pair_and_places_no_grid_index()
    print("ALL TESTS PASS")

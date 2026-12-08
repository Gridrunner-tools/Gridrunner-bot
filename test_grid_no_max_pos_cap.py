#!/usr/bin/env python3
"""Owner decision 2026-12-07: the grid's $2,500 max-position cap is removed.

Every GRID lot-sizing site must scale with the balance:
    size = max(min_order, effective_bal * risk_pct / 100 / levels)
with NO max_pos ceiling. max_pos stays for DCA, AI and manual limit orders.
"""
import re
from pathlib import Path

MAIN = Path(__file__).parent / "main.py"

SIZING_RE = re.compile(r"^[ \t]*(size|sz) = max\(min_order, .*\)[ \t]*(?:#.*)?$", re.M)


def _grid_sizing_exprs():
    src = MAIN.read_text(encoding="utf-8")
    lines = [m.group(0) for m in SIZING_RE.finditer(src)]
    # 2 grid sites (base-buy seed, per-rung) + 3 webhook forced-buy sites
    assert len(lines) == 5, "expected 5 grid sizing sites, found %d: %r" % (len(lines), lines)
    return [re.sub(r"^[ \t]*(size|sz) = ", "", ln).split("#")[0].strip() for ln in lines]


def test_grid_sizing_has_no_max_pos_ceiling():
    src = MAIN.read_text(encoding="utf-8")
    exprs = _grid_sizing_exprs()
    for expr in exprs:
        assert "max_pos" not in expr, "grid sizing still clamped by max_pos: " + expr
    # The seed buy no longer even reads max_pos.
    assert 'max_pos = float(cfg.get("max_pos", 500.0) or 500.0)' not in src


def test_grid_lot_scales_with_balance_past_old_2500_cap():
    """$10,000 balance, 90% risk, 5 levels -> $1,800 per lot, no ceiling."""
    for expr in _grid_sizing_exprs():
        env = {
            "max": max,
            "min_order": 5.0,
            "levels": 5,
            "risk_pct": 90.0,
            "effective_bal": 10000.0,
            "bal": 10000.0,
            # live config still carries max_pos; it must not affect the result
            "cfg": {"risk_pct": 90.0, "max_pos": 2500.0, "min_order_usdc": 5.0},
        }
        size = eval(expr, {"__builtins__": {}}, env)  # noqa: S307 - our own source line
        assert abs(size - 1800.0) < 1e-9, "lot size %r != 1800 for %r" % (size, expr)


def test_dca_ai_and_limit_orders_keep_max_pos():
    src = MAIN.read_text(encoding="utf-8")
    # DCA / AI / scalp sizing sites are untouched by this change.
    assert 'size     = min(usdc_bal * cfg["risk_pct"] / 100, cfg["max_pos"])' in src
    assert 'size=min(bal*cfg["risk_pct"]/100,cfg["max_pos"])' in src
    # Manual limit-order validation still rejects over-max_pos amounts.
    assert "if max_position is not None and amount_usdc > float(max_position):" in src

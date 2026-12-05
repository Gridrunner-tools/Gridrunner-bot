# Deploying the sell-lines-per-rung fix

This branch (`fix/sell-lines-per-rung`) replaces the per-lot sell line of #159
with the grid the owner asked for on 2026-12-05:

> "This will be starting a fresh grid. I want the same number of rungs. An
> initial, 5 buys and 5 sells..the sells spaced 5x further apart than the buys"

1. **A fresh grid is 5 buy rungs + 5 sell rungs at 5x the buy spacing.** At
   P = $43,238 / 5% / 9 levels the sell lines are 45,399 / 47,801 / 50,203 /
   52,605 / 55,007 — five lines, not 28.
2. **The sell rungs are the sell points.** A lot sells at the lowest sell point
   above its own entry price, whichever grid created that point. Nothing ever
   sells below its own entry.
3. **Down-shift is extend-only.** It adds buy rungs below the lowest buy rung
   plus that grid's own 5 sell points; no existing rung, buy or sell, is moved
   or re-priced. Every original sell point stays byte-identical.
4. **Up-shift past the top sell point starts a clean grid at the new price.**
   A lot still held keeps its own sell point.
5. **`live_restore.json` is `[]`** — the owner is starting over, so no old lot
   is resurrected. Persistence (`state_store.py`) stays and may only restore a
   book the bot itself saved.

## What happens on the first boot after this deploys

The log shows a fresh ladder, the base buy, and then the 5 sell lines:

```
[<PAIR>] Grid initialized for BTC/USDC: [...]
[<PAIR>] BASE BUY ... @ $<price> (grid start)
```

There must be **no** `RESTORED 30 open lot(s)` line: the shipped restore file is
empty, so the bot starts flat and buys its base lot at the current price.

## Before deploying

- `DATABASE_URL` should be set on Render (any Postgres URL). Without it
  `state_store` falls back to `/tmp`, which dies with the container.

## Tests

`python3 run_all_tests.py` — all suites pass. The two that matter:

- `test_grid_sell_points_never_move.py` (12 tests)
- `test_grid_restore_never_forgets_lots.py` (9 tests)

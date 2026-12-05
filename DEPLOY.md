# Deploying the sell-point fix

This branch (`fix/sell-points-never-move`) fixes two things:

1. **Sell points never move.** A lot's sell point is derived from its own entry
   price — `entry x (1 + 5 x spread)` — and is never stored on the ladder, so no
   shift or re-centre can move it. At the owner's 5.044% spread that is +25.2%.
2. **A restart no longer forgets a held lot.** `state_store.py` saves the ladder
   and every lot; `live_restore.json` carries the owner's 30 open lots into the
   first boot of the new code.

## What happens on the first boot after this deploys

The log must show:

```
[state_store] ...
[<PAIR>] RESTORED 30 open lot(s), cost $299.82 - each keeps its own entry and its own permanent sell point
```

That line is the acceptance check. If it is missing, or the count is not 30, the
bot is **not** holding the owner's positions — stop it before it trades.

## Before deploying

- `live_restore.json` holds the 30 lots as of the 2026-12-05 snapshot
  (`live_state2.json`): entries $44,460.25–$79,779.40, cost $299.82.
  If the live bot bought or sold anything after that snapshot, regenerate the
  file from the current `/state` before deploying, or the bot will come up
  holding a stale set.

## After deploying

Set `DATABASE_URL` on Render (any Postgres URL). Without it `state_store` falls
back to `/tmp`, which dies with the container — the *second* restart would then
fall back to `live_restore.json` and could resurrect lots that had already sold.

## What the owner gets

Every lot sells at its own line, never below its entry. If all 30 sell:

| | |
|---|---|
| Cost of the lots | $299.82 |
| Proceeds at each lot's own line | $375.44 |
| **Profit** | **+$75.62** |

Cheapest lot sells at **$55,673**; the deepest (bought at $79,779.40) sells at
**$99,900**. Under the old fused mapping the same book ended at **−$16.41**.

## Tests

`python3 run_all_tests.py` — all suites pass. The two that matter:

- `test_grid_sell_points_never_move.py` (11 tests)
- `test_grid_restore_never_forgets_lots.py` (9 tests)

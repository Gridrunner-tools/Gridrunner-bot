#!/usr/bin/env python3
"""Persistence must be observable from outside the process.

The owner mounted a Render disk at /var/data and nothing could tell him whether
state was actually landing on it. These tests pin the window we added:

  * ``state_store.describe()`` resolves the backend ("postgres" or "file"), the
    exact destination, whether it is writable, and what the last save did.
  * ``main._persist_state()`` records backend / path / last successful save
    time / lot count saved / any error into ``/state["persistence"]``.
  * the restore path records what it restored and how old the snapshot was.
"""
import json
import os
import time

import main
import state_store

_DEFAULTS = {"loaded": False, "snap": None, "applied": set()}


def _reset(tmp_path):
    """Fresh module state + a state file inside the test's temp dir."""
    os.environ["STATE_FILE"] = str(tmp_path / "bot_state.json")
    os.environ.pop("DATABASE_URL", None)
    main._restore_cache.clear()
    main._restore_cache.update({"loaded": False, "snap": None, "applied": set()})
    main._persist_status.update({
        "enabled": False, "backend": None, "path": None, "last_save_at": None,
        "last_save_iso": None, "last_save_ok": None, "lots_saved": 0,
        "saves_ok": 0, "saves_failed": 0, "error": None, "restore": None})
    main.state["positions"] = []
    main.state["grid_pairs"] = {}
    main.state["trades"] = []
    main._PERSIST_ENABLED = True
    state_store._last_save.update({"ok": None, "at": None, "backend": None,
                                   "path": None, "bytes": None, "error": None})


def _lots():
    return [{"price": 44507.15, "amount": 0.001294, "grid": 5, "strategy": "Grid"},
            {"price": 43918.21, "amount": 0.001300, "grid": 4, "strategy": "Grid"}]


def test_describe_reports_the_file_backend(tmp_path):
    _reset(tmp_path)
    info = state_store.describe()
    assert info["backend"] == "file", info
    assert info["path"] == str(tmp_path / "bot_state.json"), info
    assert info["writable"] is True, info
    assert info["database_url_set"] is False, info
    assert info["state_key"] == state_store.STATE_KEY, info


def test_describe_prefers_postgres_when_configured(tmp_path):
    _reset(tmp_path)
    os.environ["DATABASE_URL"] = "postgres://user:pw@localhost:5432/db"
    try:
        info = state_store.describe()
        assert info["database_url_set"] is True, info
        if info["psycopg2_available"]:
            assert info["backend"] == "postgres", info
            assert info["path"].startswith("bot_state:"), info
        else:
            # No driver: the file is genuinely where state goes, and describe()
            # must say so rather than pretend Postgres is working.
            assert info["backend"] == "file", info
    finally:
        os.environ.pop("DATABASE_URL", None)


def test_save_records_last_save(tmp_path):
    _reset(tmp_path)
    assert state_store.save({"positions": _lots()}) is True
    info = state_store.describe()
    last = info["last_save"]
    assert last["ok"] is True, last
    assert last["backend"] == "file", last
    assert last["path"] == str(tmp_path / "bot_state.json"), last
    assert last["error"] is None, last
    assert time.time() - last["at"] < 30, last
    assert info["snapshot_bytes"] > 0, info
    assert info["snapshot_age_seconds"] is not None, info
    assert json.load(open(str(tmp_path / "bot_state.json")))["positions"], "not written"


def test_persist_state_shows_in_state_payload(tmp_path):
    _reset(tmp_path)
    main.state["positions"] = _lots()
    assert main._persist_state() is True
    p = main._state_payload()["persistence"]
    assert p["enabled"] is True, p
    assert p["backend"] == "file", p
    assert p["path"] == str(tmp_path / "bot_state.json"), p
    assert p["last_save_ok"] is True, p
    assert p["lots_saved"] == 2, p
    assert p["last_save_at"] and p["last_save_iso"], p
    assert p["seconds_since_save"] is not None, p
    assert p["error"] is None, p
    assert p["store"]["backend"] == "file", p
    saved = json.load(open(str(tmp_path / "bot_state.json")))
    assert len(saved["positions"]) == 2, saved


def test_persist_state_records_a_failure(tmp_path):
    _reset(tmp_path)
    real_save = state_store.save

    def boom(_payload, key=None):
        raise RuntimeError("disk on fire")

    state_store.save = boom
    try:
        assert main._persist_state() is False
    finally:
        state_store.save = real_save
    p = main._state_payload()["persistence"]
    assert p["last_save_ok"] is False, p
    assert p["saves_failed"] == 1, p
    assert "disk on fire" in (p["error"] or ""), p
    assert p["last_save_at"] is None, p


def test_restore_records_what_it_restored_and_the_age(tmp_path):
    _reset(tmp_path)
    real_load, real_age = state_store.load, state_store.age_seconds
    state_store.load = lambda key=None: {
        "grid_pairs": {"BTC/USDC": {"filled": {}}},
        "positions": _lots(),
        "trades": [{"side": "BUY"}],
        "pnl": 1.5,
    }
    state_store.age_seconds = lambda key=None: 120.0
    try:
        main._bootstrap_state()
    finally:
        state_store.load, state_store.age_seconds = real_load, real_age
    r = main._state_payload()["persistence"]["restore"]
    assert r["found"] is True and r["mode"] == "full", r
    assert r["source"] == "state_store", r
    assert r["lots_restored"] == 2, r
    assert r["snapshot_age_seconds"] == 120.0, r
    assert r["pairs"] == ["BTC/USDC"], r
    assert abs(r["cost_usd"] - (44507.15 * 0.001294 + 43918.21 * 0.0013)) < 0.01, r


def test_restore_records_a_stale_snapshot(tmp_path):
    _reset(tmp_path)
    real_load, real_age = state_store.load, state_store.age_seconds
    state_store.load = lambda key=None: {"positions": _lots(), "grid_pairs": {}}
    state_store.age_seconds = lambda key=None: 7200.0
    try:
        main._bootstrap_state()
    finally:
        state_store.load, state_store.age_seconds = real_load, real_age
    r = main._state_payload()["persistence"]["restore"]
    assert r["mode"] == "stale_lots_only", r
    assert r["snapshot_age_seconds"] == 7200.0, r
    assert r["snapshot_age_hours"] == 2.0, r
    assert r["lots_restored"] == 2, r


def test_restore_with_nothing_saved_is_recorded(tmp_path):
    _reset(tmp_path)
    main._bootstrap_state()
    r = main._state_payload()["persistence"]["restore"]
    assert r["found"] is False and r["mode"] == "none", r


def test_persistence_object_is_json_serializable(tmp_path):
    _reset(tmp_path)
    main.state["positions"] = _lots()
    main._persist_state()
    blob = json.dumps(main._state_payload(), default=str)
    assert '"persistence"' in blob, blob[:200]


if __name__ == "__main__":
    import tempfile
    from pathlib import Path
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        with tempfile.TemporaryDirectory() as d:
            fn(Path(d))
        print("ok", fn.__name__)
    print("%d passed" % len(fns))

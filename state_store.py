"""Durable storage for the grid bot's live state.

The problem this exists to solve: `main.py` keeps everything — the ladder, every
filled lot's entry price, the trade log — in memory only. A restart (a Render
redeploy, a crash, the free tier sleeping) throws all of it away and the next
tick builds a fresh ladder at the current price. On 2026-12-05 that would have
silently discarded ~30 open lots bought between $44,460 and $79,779.

Storage order of preference:
  1. DATABASE_URL (Postgres) — survives redeploys, no disk needed.
  2. STATE_FILE, default /var/data/bot_state.json — needs a mounted disk.
  3. /tmp/bot_state.json — last resort; survives a process crash, not a restart.

Nothing here is ever allowed to stop the bot: every failure is logged and
swallowed. A bot that cannot save is still better than a bot that will not run.
"""
import json
import os
import time

STATE_KEY = "grid_main"
_DEFAULT_FILE = "/var/data/bot_state.json"
_FALLBACK_FILE = "/tmp/bot_state.json"


def _log(msg):
    print(f"[state_store] {msg}", flush=True)


def _file_path():
    p = os.environ.get("STATE_FILE") or _DEFAULT_FILE
    d = os.path.dirname(p) or "."
    try:
        os.makedirs(d, exist_ok=True)
        probe = os.path.join(d, ".w")
        with open(probe, "w") as f:
            f.write("1")
        os.remove(probe)
        return p
    except Exception:
        return _FALLBACK_FILE


def _pg():
    url = os.environ.get("DATABASE_URL")
    if not url:
        return None
    try:
        import psycopg2
    except Exception:
        return None
    return url


# What the last save actually did. The owner mounted a Render disk and has no
# way to tell from outside the process whether state is landing on it, so every
# save records the backend it resolved to, the destination it wrote, when, and
# any error it hit (a save that fell back from Postgres to the file still
# succeeds, and still reports the Postgres error here).
_last_save = {
    "ok": None,
    "at": None,
    "backend": None,
    "path": None,
    "bytes": None,
    "error": None,
}


def _mark_saved(backend, path, nbytes, error=None):
    _last_save.update({"ok": True, "at": time.time(), "backend": backend,
                       "path": path, "bytes": nbytes, "error": error})


def describe():
    """Resolve, without writing anything, where state is being saved.

    Returns a plain dict so main.py can put it straight into the /state JSON:
    which backend is in use ("postgres" or "file"), the exact destination,
    whether that destination is usable right now, how old the snapshot on disk
    is, and what the last save did.
    """
    url_set = bool(os.environ.get("DATABASE_URL"))
    psycopg2_ok = False
    if url_set:
        try:
            import psycopg2  # noqa: F401
            psycopg2_ok = True
        except Exception:
            psycopg2_ok = False
    backend = "postgres" if (url_set and psycopg2_ok) else "file"
    info = {
        "backend": backend,
        "state_key": STATE_KEY,
        "database_url_set": url_set,
        "psycopg2_available": psycopg2_ok,
        "path": None,
        "writable": None,
        "fallback_path": _FALLBACK_FILE,
        "disk_mounted": os.path.isdir(os.path.dirname(_DEFAULT_FILE) or "/"),
        "snapshot_bytes": None,
        "snapshot_age_seconds": None,
        "error": None,
    }
    if backend == "postgres":
        info["path"] = "bot_state:%s" % STATE_KEY
        info["writable"] = True
    else:
        path = os.environ.get("STATE_FILE") or _DEFAULT_FILE
        d = os.path.dirname(path) or "."
        writable = os.path.isdir(d) and os.access(d, os.W_OK)
        if not writable:
            info["error"] = "disk path not writable: %s" % path
            path = _FALLBACK_FILE
            writable = os.access("/tmp", os.W_OK)
        info["path"] = path
        info["writable"] = bool(writable)
        try:
            st = os.stat(path)
            info["snapshot_bytes"] = st.st_size
            info["snapshot_age_seconds"] = round(time.time() - st.st_mtime, 1)
        except Exception:
            pass
    info["last_save"] = dict(_last_save)
    return info


def _ensure_table(conn):
    with conn.cursor() as cur:
        cur.execute(
            "CREATE TABLE IF NOT EXISTS bot_state ("
            " key TEXT PRIMARY KEY,"
            " payload TEXT NOT NULL,"
            " updated_at TIMESTAMPTZ NOT NULL DEFAULT now())"
        )
    conn.commit()


def save(payload, key=STATE_KEY):
    """Persist a JSON-serialisable payload. Returns True on success."""
    blob = json.dumps(payload, default=str)
    url = _pg()
    if url:
        try:
            import psycopg2
            with psycopg2.connect(url) as conn:
                _ensure_table(conn)
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO bot_state (key, payload, updated_at) VALUES (%s,%s,now())"
                        " ON CONFLICT (key) DO UPDATE SET payload=EXCLUDED.payload,"
                        " updated_at=now()",
                        (key, blob),
                    )
                conn.commit()
            _mark_saved("postgres", "bot_state:%s" % key, len(blob))
            return True
        except Exception as e:
            _log(f"postgres save failed ({e}); falling back to file")
            pg_error = "postgres: %s" % e
    else:
        pg_error = None
    path = _file_path()
    try:
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            f.write(blob)
        os.replace(tmp, path)
        _mark_saved("file", path, len(blob), pg_error)
        return True
    except Exception as e:
        _log(f"file save failed: {e}")
        _last_save.update({"ok": False, "at": None, "backend": "file",
                           "path": path, "bytes": None,
                           "error": "file: %s" % e})
        return False


def load(key=STATE_KEY):
    """Return the last saved payload, or None."""
    url = _pg()
    if url:
        try:
            import psycopg2
            with psycopg2.connect(url) as conn:
                _ensure_table(conn)
                with conn.cursor() as cur:
                    cur.execute("SELECT payload FROM bot_state WHERE key=%s", (key,))
                    row = cur.fetchone()
            if row:
                return json.loads(row[0])
        except Exception as e:
            _log(f"postgres load failed ({e}); falling back to file")
    for path in (_file_path(), _FALLBACK_FILE):
        try:
            with open(path) as f:
                return json.load(f)
        except FileNotFoundError:
            continue
        except Exception as e:
            _log(f"file load failed at {path}: {e}")
    return None


def age_seconds(key=STATE_KEY):
    """How old the saved state is, or None if there is none."""
    url = _pg()
    if url:
        try:
            import psycopg2
            with psycopg2.connect(url) as conn:
                _ensure_table(conn)
                with conn.cursor() as cur:
                    cur.execute("SELECT updated_at FROM bot_state WHERE key=%s", (key,))
                    row = cur.fetchone()
            if row:
                return (time.time() - row[0].timestamp())
        except Exception:
            pass
    for path in (_file_path(), _FALLBACK_FILE):
        try:
            return time.time() - os.path.getmtime(path)
        except Exception:
            continue
    return None

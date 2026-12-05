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
            return True
        except Exception as e:
            _log(f"postgres save failed ({e}); falling back to file")
    path = _file_path()
    try:
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            f.write(blob)
        os.replace(tmp, path)
        return True
    except Exception as e:
        _log(f"file save failed: {e}")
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

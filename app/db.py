import os, sqlite3, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("CLIPPER_DATA") or ROOT / "data")
DATA.mkdir(exist_ok=True)
DB_PATH = DATA / "clipper.db"
_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  url TEXT NOT NULL, title TEXT, kind TEXT DEFAULT 'vod',
  vertical INTEGER DEFAULT 1, max_clips INTEGER DEFAULT 5,
  stage TEXT DEFAULT 'queued', progress REAL DEFAULT 0,
  error TEXT, video_path TEXT, created REAL, updated REAL
);
CREATE TABLE IF NOT EXISTS clips(
  id INTEGER PRIMARY KEY AUTOINCREMENT, source_id INTEGER,
  start REAL, end REAL, title TEXT, description TEXT, tags TEXT, reason TEXT,
  status TEXT DEFAULT 'cutting', path TEXT, video_id TEXT, error TEXT,
  created REAL, updated REAL
);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS logs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, source_id INTEGER, msg TEXT
);
"""
DEFAULTS = {"auto_upload": "0", "daily_upload_limit": "6", "privacy": "private",
            "credit_source": "1", "claude_model": "",
            # "claude": a Claude Code session runs each job with openshorts + clipper tools.
            # "builtin": the original fixed pipeline (yt-dlp captions -> claude -p -> ffmpeg).
            "engine": "builtin"}

# columns added after the first release; applied idempotently on startup
MIGRATIONS = [
    "ALTER TABLE sources ADD COLUMN rights_confirmed INTEGER DEFAULT 0",
    "ALTER TABLE sources ADD COLUMN notes TEXT",
    "ALTER TABLE sources ADD COLUMN session_log TEXT",
    "ALTER TABLE clips ADD COLUMN origin TEXT",
]


def conn():
    c = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


_c = conn()
with _lock:
    _c.executescript(SCHEMA)
    for m in MIGRATIONS:
        try:
            _c.execute(m)
        except sqlite3.OperationalError:
            pass  # column already exists
    for k, v in DEFAULTS.items():
        _c.execute("INSERT OR IGNORE INTO settings VALUES(?,?)", (k, v))
    _c.commit()


def q(sql, args=()):
    with _lock:
        return [dict(r) for r in _c.execute(sql, args).fetchall()]


def one(sql, args=()):
    r = q(sql, args)
    return r[0] if r else None


def run(sql, args=()):
    with _lock:
        cur = _c.execute(sql, args)
        _c.commit()
        return cur.lastrowid


def update(table, id_, **kw):
    kw["updated"] = time.time()
    cols = ", ".join(f"{k}=?" for k in kw)
    run(f"UPDATE {table} SET {cols} WHERE id=?", (*kw.values(), id_))


def setting(key):
    r = one("SELECT value FROM settings WHERE key=?", (key,))
    return r["value"] if r else DEFAULTS.get(key)


def log(source_id, msg):
    run("INSERT INTO logs(ts,source_id,msg) VALUES(?,?,?)", (time.time(), source_id, msg))

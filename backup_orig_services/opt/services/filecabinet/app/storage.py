import os
import sqlite3
from contextlib import contextmanager

ROOT = os.environ.get("FILECABINET_ROOT", os.path.join(os.path.dirname(__file__), "..", "data", "store"))
DB_PATH = os.environ.get("FILECABINET_DB", os.path.join(os.path.dirname(__file__), "..", "data", "filecabinet.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL
);
"""

def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    os.makedirs(users_root(), exist_ok=True)
    os.makedirs(published_root(), exist_ok=True)
    os.makedirs(vault_root(), exist_ok=True)
    with get_conn() as conn:
        conn.executescript(SCHEMA)

@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()

def users_root():
    return os.path.join(ROOT, "users")

def published_root():
    return os.path.join(ROOT, "published")

def vault_root():

    return os.path.join(ROOT, "vault")

def user_dir(username):
    d = os.path.join(users_root(), username)
    return d

def list_user_files(username):
    import os as _os
    d = user_dir(username)
    if not _os.path.isdir(d):
        return []
    out = []
    for n in sorted(_os.listdir(d)):
        fp = _os.path.join(d, n)
        if _os.path.isfile(fp) and not _os.path.islink(fp):
            out.append({"name": n, "size": _os.path.getsize(fp)})
    return out

def ensure_user_dir(username):
    d = user_dir(username)
    os.makedirs(d, exist_ok=True)
    return d

def create_user(username, password_hash):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            (username, password_hash),
        )
        ensure_user_dir(username)
        return cur.lastrowid

def get_user_by_username(username):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        return dict(row) if row else None

def get_user_by_id(user_id):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row) if row else None

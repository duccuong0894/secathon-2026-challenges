import os
import sqlite3
from contextlib import contextmanager

DB_PATH = os.environ.get("STATUSWATCH_DB", os.path.join(os.path.dirname(__file__), "..", "data", "statuswatch.db"))
SECRETS_DIR = os.environ.get("STATUSWATCH_SECRETS", os.path.join(os.path.dirname(__file__), "..", "data", "secrets"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    is_ops INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_username TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS system_secrets (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    os.makedirs(SECRETS_DIR, exist_ok=True)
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

def create_user(username, password_hash, is_ops=False):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, is_ops) VALUES (?, ?, ?)",
            (username, password_hash, int(is_ops)),
        )
        return cur.lastrowid

def get_user_by_username(username):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        return dict(row) if row else None

def get_user_by_id(user_id):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row) if row else None

def create_report(owner_username, title, body):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO reports (owner_username, title, body) VALUES (?, ?, ?)",
            (owner_username, title, body),
        )
        return cur.lastrowid

def list_reports_for_user(owner_username):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, title FROM reports WHERE owner_username = ? ORDER BY id DESC",
            (owner_username,)).fetchall()
        return [{"id": r["id"], "title": r["title"]} for r in rows]

def get_report(report_id):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
        return dict(row) if row else None

def set_secret(name, value):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO system_secrets (name, value) VALUES (?, ?) "
            "ON CONFLICT(name) DO UPDATE SET value = excluded.value",
            (name, value),
        )

def get_secret(name):
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM system_secrets WHERE name = ?", (name,)).fetchone()
        return row["value"] if row else None

def system_report_path():
    return os.path.join(SECRETS_DIR, "system_report.txt")

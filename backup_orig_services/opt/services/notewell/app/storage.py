import os
import sqlite3
from contextlib import contextmanager

DB_PATH = os.environ.get("NOTEWELL_DB", os.path.join(os.path.dirname(__file__), "..", "data", "notewell.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id INTEGER NOT NULL,
    content TEXT NOT NULL,
    shared_with TEXT NOT NULL DEFAULT '',
    FOREIGN KEY(owner_id) REFERENCES users(id)
);
"""

def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with get_conn() as conn:
        conn.executescript(SCHEMA)

@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()

def create_user(username, password_hash, is_admin=False):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
            (username, password_hash, int(is_admin)),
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

def create_note(owner_id, content, shared_with=""):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO notes (owner_id, content, shared_with) VALUES (?, ?, ?)",
            (owner_id, content, shared_with),
        )
        return cur.lastrowid

def list_notes_for_user(uid):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM notes WHERE owner_id = ? "
            "OR (',' || shared_with || ',') LIKE ? ORDER BY id DESC",
            (uid, "%,{},%".format(int(uid))),
        ).fetchall()
        return rows

def get_note(note_id):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
        return dict(row) if row else None

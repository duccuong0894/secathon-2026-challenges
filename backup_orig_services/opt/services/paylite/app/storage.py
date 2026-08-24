import os
import sqlite3
import time
from contextlib import contextmanager

DB_PATH = os.environ.get("PAYLITE_DB", os.path.join(os.path.dirname(__file__), "..", "data", "paylite.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    credits INTEGER NOT NULL DEFAULT 0,
    is_finance INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_username TEXT NOT NULL,
    description TEXT NOT NULL,
    amount INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS vouchers (
    code TEXT PRIMARY KEY,
    owner_username TEXT NOT NULL,
    value INTEGER NOT NULL,
    redeemed INTEGER NOT NULL DEFAULT 0,
    redeemed_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL,
    ts REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS premium (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    content TEXT NOT NULL
);
"""

def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with get_conn() as conn:
        conn.executescript(SCHEMA)

@contextmanager
def get_conn():

    conn = sqlite3.connect(DB_PATH, isolation_level=None, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 10000")
    try:
        yield conn
    finally:
        conn.close()

def connect_ro():

    uri = "file:" + os.path.abspath(DB_PATH) + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn

def create_user(username, password_hash, credits=0, is_finance=False):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, credits, is_finance) VALUES (?, ?, ?, ?)",
            (username, password_hash, credits, int(is_finance)),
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

def add_credits(user_id, amount):
    with get_conn() as conn:
        conn.execute("UPDATE users SET credits = credits + ? WHERE id = ?", (amount, user_id))

def add_invoice(owner_username, description, amount=0):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO invoices (owner_username, description, amount) VALUES (?, ?, ?)",
            (owner_username, description, amount),
        )
        return cur.lastrowid

def search_invoices(username, q):
    conn = connect_ro()
    try:
        sql = (
            "SELECT id, description, amount FROM invoices "
            "WHERE owner_username = '" + username + "' AND description LIKE '%" + q + "%'"
        )
        rows = conn.execute(sql).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()

def count_invoices():
    with get_conn() as conn:
        return conn.execute("SELECT COUNT(*) AS n FROM invoices").fetchone()["n"]

def create_voucher(code, owner_username, value):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO vouchers (code, owner_username, value, redeemed, redeemed_count) "
            "VALUES (?, ?, ?, 0, 0)",
            (code, owner_username, value),
        )

def get_voucher(code):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM vouchers WHERE code = ?", (code,)).fetchone()
        return dict(row) if row else None

def list_vouchers(owner_username):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT code, value, redeemed FROM vouchers WHERE owner_username = ?", (owner_username,)
        ).fetchall()
        return [dict(r) for r in rows]

def mark_voucher_redeemed(code):
    with get_conn() as conn:
        conn.execute(
            "UPDATE vouchers SET redeemed = 1, redeemed_count = redeemed_count + 1 WHERE code = ?",
            (code,),
        )

def audit_log(username, action, detail):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO audit (username, action, detail, ts) VALUES (?, ?, ?, ?)",
            (username, action, detail, time.time()),
        )

def set_premium_content(content):
    with get_conn() as conn:
        conn.execute("DELETE FROM premium")
        conn.execute("INSERT INTO premium (content) VALUES (?)", (content,))

def get_premium_content():
    with get_conn() as conn:
        row = conn.execute("SELECT content FROM premium ORDER BY id DESC LIMIT 1").fetchone()
        return row["content"] if row else None

def append_premium_content(content, keep=16):
    with get_conn() as conn:
        conn.execute("INSERT INTO premium (content) VALUES (?)", (content,))
        conn.execute(
            "DELETE FROM premium WHERE id NOT IN "
            "(SELECT id FROM premium ORDER BY id DESC LIMIT ?)", (keep,)
        )

def list_premium_contents():
    with get_conn() as conn:
        return [r["content"] for r in
                conn.execute("SELECT content FROM premium ORDER BY id DESC").fetchall()]

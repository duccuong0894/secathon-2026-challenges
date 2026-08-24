
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time

from flask import (
    Flask, request, jsonify, redirect, url_for, render_template, make_response,
)

DB = os.environ.get("GIFTLOOP_DB", "/var/lib/giftloop/market.db")
LEDGER_DB = os.environ.get("GIFTLOOP_LEDGER_DB", "/var/lib/giftloop/ledger.db")
EXPORT_DB = os.environ.get("GIFTLOOP_EXPORT_DB", "/var/lib/giftloop/export.db")
PORT = int(os.environ.get("GIFTLOOP_PORT", "5000"))
INTERNAL_SECRET = os.environ.get("GIFTLOOP_INTERNAL_SECRET", "change-me-internal")
EXPORT_SECRET = os.environ.get("GIFTLOOP_EXPORT_SECRET", "change-me-export").encode()

USERNAME_RE = re.compile(r"^[a-zA-Z0-9_-]{3,32}$")
PROMO_CODE = "WELCOME"
PROMO_AMOUNT = 100000

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

@app.before_request
def _enforce_body_limit():
    _cl = request.content_length
    if _cl is not None and _cl > app.config["MAX_CONTENT_LENGTH"]:
        from flask import abort
        abort(413)

@app.context_processor
def _hola_suite_urls():

    import os
    slugs = ("notes", "pay", "files", "status", "rewards", "research")
    return {"suite_urls": {s: os.environ.get("SUITE_URL_" + s.upper(), "#") for s in slugs}}

class _PrefixMiddleware:

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        prefix = environ.get("HTTP_X_FORWARDED_PREFIX", "")
        if prefix:
            environ["SCRIPT_NAME"] = prefix.rstrip("/")
        return self.wsgi_app(environ, start_response)

app.wsgi_app = _PrefixMiddleware(app.wsgi_app)

def _connect(path):
    d = sqlite3.connect(path, timeout=10)
    d.row_factory = sqlite3.Row
    d.execute("PRAGMA busy_timeout=5000")
    return d

def mdb():
    return _connect(DB)

def ldb():
    return _connect(LEDGER_DB)

def edb():
    return _connect(EXPORT_DB)

def init_db():
    for path in (DB, LEDGER_DB, EXPORT_DB):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        d = _connect(path)
        d.execute("PRAGMA journal_mode=WAL")
        d.close()

    d = mdb()
    d.executescript(
        """
        CREATE TABLE IF NOT EXISTS users(
            id          INTEGER PRIMARY KEY,
            username    TEXT UNIQUE,
            password    TEXT,
            token       TEXT,
            bio         TEXT DEFAULT '',
            filter_pref TEXT DEFAULT '',
            balance     INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS vouchers(
            id     INTEGER PRIMARY KEY,
            code   TEXT UNIQUE,
            amount INTEGER
        );
        CREATE TABLE IF NOT EXISTS redemptions(
            id      INTEGER PRIMARY KEY,
            user    INTEGER,
            voucher INTEGER,
            amount  INTEGER,
            status  TEXT DEFAULT 'pending'
        );
        CREATE TABLE IF NOT EXISTS listings(
            id      INTEGER PRIMARY KEY,
            seller  INTEGER,
            title   TEXT,
            content TEXT,
            price   INTEGER
        );
        CREATE TABLE IF NOT EXISTS purchases(
            id      INTEGER PRIMARY KEY,
            buyer   INTEGER,
            listing INTEGER
        );
        CREATE TABLE IF NOT EXISTS audit_log(
            id      INTEGER PRIMARY KEY,
            user    INTEGER,
            action  TEXT,
            ts      INTEGER
        );
        """
    )
    d.execute(
        "INSERT OR IGNORE INTO vouchers(code,amount) VALUES(?,?)",
        (PROMO_CODE, PROMO_AMOUNT),
    )
    d.commit()
    d.close()

    d = ldb()
    d.executescript(
        """
        CREATE TABLE IF NOT EXISTS ledger_keys(
            username TEXT PRIMARY KEY,
            api_key  TEXT
        );
        CREATE TABLE IF NOT EXISTS ledger(
            id    INTEGER PRIMARY KEY,
            user  TEXT,
            delta INTEGER,
            note  TEXT,
            ts    INTEGER
        );
        """
    )
    d.commit()
    d.close()

    d = edb()
    d.executescript(
        """
        CREATE TABLE IF NOT EXISTS report_flags(
            id   INTEGER PRIMARY KEY,
            flag TEXT
        );
        """
    )
    d.commit()
    d.close()

def audit(d, uid, action):
    d.execute(
        "INSERT INTO audit_log(user,action,ts) VALUES(?,?,?)",
        (uid, action, int(time.time())),
    )
    d.commit()

def settle(d, uid):
    rows = d.execute(
        "SELECT * FROM redemptions WHERE user=? AND status='pending'", (uid,)
    ).fetchall()
    for r in rows:
        d.execute("UPDATE users SET balance = balance + ? WHERE id=?", (r["amount"], uid))
        d.execute("UPDATE redemptions SET status='settled' WHERE id=?", (r["id"],))
    d.commit()

def ledger_post(d, username, delta, note):
    d.execute(
        "INSERT INTO ledger(user,delta,note,ts) VALUES(?,?,?,?)",
        (username, delta, note, int(time.time())),
    )

def ledger_api_key(d, username):
    row = d.execute(
        "SELECT api_key FROM ledger_keys WHERE username=?", (username,)
    ).fetchone()
    if row:
        return row["api_key"]
    key = secrets.token_hex(16)
    d.execute("INSERT INTO ledger_keys(username,api_key) VALUES(?,?)", (username, key))
    d.commit()
    return key

def wants_json():
    return (
        "application/json" in request.headers.get("Accept", "")
        or request.args.get("format") == "json"
    )

def _hash(s):
    return hashlib.sha256(("gl:" + s).encode()).hexdigest()

def current_user():
    tok = request.headers.get("X-Token") or request.cookies.get("token")
    if not tok:
        return None
    d = mdb()
    u = d.execute("SELECT * FROM users WHERE token=?", (_hash(tok),)).fetchone()
    d.close()
    return u

def form_or_json():
    if request.is_json:
        return request.get_json(silent=True) or {}
    return request.form

def _export_keystream(nonce, n):
    out = b""
    i = 0
    while len(out) < n:
        out += hashlib.sha256(EXPORT_SECRET + nonce + i.to_bytes(4, "big")).digest()
        i += 1
    return out[:n]

def _issue_export_token(username):

    nonce = hashlib.sha256(EXPORT_SECRET + b"|" + username.encode()).digest()[:8]
    payload = "u={}&a=0&e={}".format(username, int(time.time()) + 3600).encode()
    ks = _export_keystream(nonce, len(payload))
    ct = bytes(a ^ b for a, b in zip(payload, ks))
    return (
        base64.urlsafe_b64encode(nonce).decode().rstrip("=")
        + "."
        + base64.urlsafe_b64encode(ct).decode().rstrip("=")
    )

def _b64url_decode(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

def _read_export_token(tok):
    try:
        nraw, craw = tok.split(".")
        nonce = _b64url_decode(nraw)
        ct = _b64url_decode(craw)
        ks = _export_keystream(nonce, len(ct))
        pt = bytes(a ^ b for a, b in zip(ct, ks)).decode()
        parts = {}
        for piece in pt.split("&"):
            k, v = piece.split("=", 1)
            parts[k] = v
        if int(parts.get("e", "0")) < int(time.time()):
            return None
        return parts
    except (ValueError, UnicodeDecodeError):
        return None

@app.route("/", methods=["GET"])
def index():
    return render_template("index.html", user=current_user())

@app.route("/register", methods=["POST"])
def register():
    data = form_or_json()
    u, p = data.get("username"), data.get("password")
    if not u or not p or not USERNAME_RE.match(u or ""):
        if wants_json():
            return jsonify(error="username (3-32 chars of a-z 0-9 _ -) and password required"), 400
        return render_template("index.html", user=None, error="invalid username or password"), 400
    tok = secrets.token_hex(16)
    d = mdb()
    try:
        d.execute(
            "INSERT INTO users(username,password,token) VALUES(?,?,?)",
            (u, _hash(p), _hash(tok)),
        )
        d.commit()
    except sqlite3.IntegrityError:
        d.close()
        if wants_json():
            return jsonify(error="user exists"), 409
        return render_template("index.html", user=None, error="user exists"), 409
    d.close()
    if wants_json():
        return jsonify(token=tok)
    resp = make_response(redirect(url_for("wallet")))
    resp.set_cookie("token", tok)
    return resp

@app.route("/login", methods=["POST"])
def login():
    data = form_or_json()
    u, p = data.get("username"), data.get("password")
    d = mdb()
    row = d.execute(
        "SELECT * FROM users WHERE username=? AND password=?", (u, _hash(p))
    ).fetchone()
    d.close()
    if not row:
        if wants_json():
            return jsonify(error="invalid credentials"), 401
        return render_template("index.html", user=None, error="invalid credentials"), 401
    tok = secrets.token_hex(16)
    d = mdb()
    d.execute("UPDATE users SET token=? WHERE id=?", (_hash(tok), row["id"]))
    d.commit()
    d.close()
    if wants_json():
        return jsonify(token=tok)
    resp = make_response(redirect(url_for("wallet")))
    resp.set_cookie("token", tok)
    return resp

@app.route("/profile", methods=["GET"])
def profile():
    u = current_user()
    if not u:
        return redirect(url_for("index"))
    if wants_json():
        return jsonify(
            username=u["username"], bio=u["bio"], filter=u["filter_pref"]
        )
    return render_template("profile.html", user=u)

@app.route("/profile", methods=["POST"])
def profile_save():
    u = current_user()
    if not u:
        return jsonify(error="auth required"), 401
    data = form_or_json()
    bio = data.get("bio")
    filt = data.get("filter")
    d = mdb()
    if bio is not None:
        d.execute("UPDATE users SET bio=? WHERE id=?", (str(bio)[:500], u["id"]))
    if filt is not None:
        d.execute("UPDATE users SET filter_pref=? WHERE id=?", (str(filt)[:200], u["id"]))
    d.commit()
    d.close()
    if wants_json():
        return jsonify(ok=True)
    return redirect(url_for("profile"))

@app.route("/wallet", methods=["GET"])
def wallet():
    u = current_user()
    if not u:
        return redirect(url_for("index"))
    d = mdb()
    settle(d, u["id"])
    u = d.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
    hist = d.execute(
        "SELECT r.amount, r.status, v.code FROM redemptions r "
        "JOIN vouchers v ON v.id = r.voucher WHERE r.user=? ORDER BY r.id DESC",
        (u["id"],),
    ).fetchall()
    d.close()
    if wants_json():
        return jsonify(
            balance=u["balance"],
            promo=PROMO_CODE,
            redemptions=[dict(r) for r in hist],
        )
    return render_template("wallet.html", user=u, promo=PROMO_CODE, redemptions=hist)

@app.route("/wallet/redeem", methods=["POST"])
def redeem():
    u = current_user()
    if not u:
        return jsonify(error="auth required"), 401
    code = (form_or_json().get("code") or "").strip()
    d = mdb()
    v = d.execute("SELECT * FROM vouchers WHERE code=?", (code,)).fetchone()
    if not v:
        d.close()
        return jsonify(error="unknown voucher"), 404
    dup = d.execute(
        "SELECT 1 FROM redemptions WHERE user=? AND voucher=?", (u["id"], v["id"])
    ).fetchone()
    if dup:
        d.close()
        return jsonify(error="already redeemed"), 409
    audit(d, u["id"], "redeem " + code)
    d.execute(
        "INSERT INTO redemptions(user,voucher,amount,status) VALUES(?,?,?,'pending')",
        (u["id"], v["id"], v["amount"]),
    )
    d.commit()
    settle(d, u["id"])
    d.close()
    if wants_json():
        return jsonify(ok=True, amount=v["amount"])
    return redirect(url_for("wallet"))

@app.route("/listings", methods=["GET"])
def listings():
    u = current_user()
    if not u:
        return redirect(url_for("index"))
    q = request.args.get("q")
    if q is None:
        q = u["filter_pref"] or ""
    d = mdb()
    try:
        rows = d.execute(
            "SELECT l.id, l.title, l.price, u.username AS seller FROM listings l "
            "JOIN users u ON u.id = l.seller "
            "WHERE l.title LIKE '%" + q + "%' ORDER BY l.id DESC"
        ).fetchall()
    except sqlite3.Error:
        d.close()
        return jsonify(error="bad filter"), 500
    d.close()
    if wants_json():
        return jsonify(listings=[dict(r) for r in rows])
    return render_template("listings.html", user=u, listings=rows, q=q)

@app.route("/listings", methods=["POST"])
def create_listing():
    u = current_user()
    if not u:
        return jsonify(error="auth required"), 401
    data = form_or_json()
    title = data.get("title", "gift code")[:80]
    content = data.get("content", "")
    try:
        price = int(data.get("price", 0))
    except (TypeError, ValueError):
        price = -1
    if price <= 0:
        return jsonify(error="price must be positive"), 400
    d = mdb()
    cur = d.execute(
        "INSERT INTO listings(seller,title,content,price) VALUES(?,?,?,?)",
        (u["id"], title, content, price),
    )
    d.commit()
    nid = cur.lastrowid
    d.close()
    if wants_json():
        return jsonify(id=nid)
    return redirect(url_for("listings"))

def _has_purchased(d, uid, lid):
    return d.execute(
        "SELECT 1 FROM purchases WHERE buyer=? AND listing=?", (uid, lid)
    ).fetchone() is not None

@app.route("/listings/<int:lid>", methods=["GET"])
def get_listing(lid):
    u = current_user()
    if not u:
        return jsonify(error="auth required"), 401
    d = mdb()
    l = d.execute(
        "SELECT l.*, u.username AS seller_name FROM listings l "
        "JOIN users u ON u.id = l.seller WHERE l.id=?",
        (lid,),
    ).fetchone()
    if not l:
        d.close()
        return jsonify(error="not found"), 404
    owned = l["seller"] == u["id"] or _has_purchased(d, u["id"], lid)
    d.close()
    body = {"id": l["id"], "title": l["title"], "price": l["price"], "seller": l["seller_name"]}
    if owned:
        body["content"] = l["content"]
    if wants_json():
        return jsonify(body)
    return render_template("listing.html", user=u, l=l, owned=owned)

@app.route("/listings/<int:lid>/buy", methods=["POST"])
def buy_listing(lid):
    u = current_user()
    if not u:
        return jsonify(error="auth required"), 401
    d = mdb()
    l = d.execute("SELECT * FROM listings WHERE id=?", (lid,)).fetchone()
    if not l:
        d.close()
        return jsonify(error="not found"), 404
    if l["seller"] == u["id"]:
        d.close()
        return jsonify(error="cannot buy your own listing"), 400
    if _has_purchased(d, u["id"], lid):
        d.close()
        return jsonify(error="already purchased"), 409
    cur = d.execute(
        "UPDATE users SET balance = balance - ? WHERE id=? AND balance >= ?",
        (l["price"], u["id"], l["price"]),
    )
    if cur.rowcount == 0:
        d.close()
        return jsonify(error="insufficient funds"), 402
    d.execute("UPDATE users SET balance = balance + ? WHERE id=?", (l["price"], l["seller"]))
    d.execute("INSERT INTO purchases(buyer,listing) VALUES(?,?)", (u["id"], lid))
    ld = ldb()
    ledger_post(ld, u["username"], -l["price"], "buy listing #%d" % lid)
    seller = d.execute("SELECT username FROM users WHERE id=?", (l["seller"],)).fetchone()
    ledger_post(ld, seller["username"], l["price"], "sale listing #%d" % lid)
    ld.commit()
    ld.close()
    d.commit()
    d.close()
    if wants_json():
        return jsonify(ok=True)
    return redirect(url_for("get_listing", lid=lid))

@app.route("/orders", methods=["GET"])
def orders():
    u = current_user()
    if not u:
        return redirect(url_for("index"))
    d = mdb()
    rows = d.execute(
        "SELECT l.id, l.title, l.price, l.content FROM purchases p "
        "JOIN listings l ON l.id = p.listing WHERE p.buyer=? ORDER BY p.id DESC",
        (u["id"],),
    ).fetchall()
    d.close()
    if wants_json():
        return jsonify(orders=[dict(r) for r in rows])
    return render_template("orders.html", user=u, orders=rows)

@app.route("/ledger", methods=["GET"])
def ledger_page():
    u = current_user()
    if not u:
        return redirect(url_for("index"))
    d = ldb()
    key = ledger_api_key(d, u["username"])
    rows = d.execute(
        "SELECT * FROM ledger WHERE user=? ORDER BY id DESC", (u["username"],)
    ).fetchall()
    d.close()
    return render_template("ledger.html", user=u, rows=rows, api_key=key)

@app.route("/ledger/key", methods=["GET"])
def ledger_key():
    u = current_user()
    if not u:
        return jsonify(error="auth required"), 401
    d = ldb()
    key = ledger_api_key(d, u["username"])
    d.close()
    return jsonify(api_key=key)

@app.route("/ledger/statement", methods=["GET"])
def ledger_statement():
    u = current_user()
    if not u:
        return jsonify(error="auth required"), 401
    d = ldb()
    rows = d.execute(
        "SELECT delta, note, ts FROM ledger WHERE user=? ORDER BY id", (u["username"],)
    ).fetchall()
    d.close()
    return jsonify(user=u["username"], rows=[dict(r) for r in rows])

@app.route("/ledger/api", methods=["POST"])
def ledger_api():
    raw = request.get_data(as_text=True)
    try:
        pairs = json.loads(raw, object_pairs_hook=lambda p: p)
        if not isinstance(pairs, list):
            raise ValueError("object expected")
    except ValueError:
        return jsonify(error="bad json"), 400

    params_first = {}
    for k, v in pairs:
        if k not in params_first:
            params_first[k] = v

    obj = dict(pairs)

    frm = params_first.get("from", "")
    d = ldb()
    key_row = d.execute(
        "SELECT api_key FROM ledger_keys WHERE username=?", (frm,)
    ).fetchone()
    if not key_row:
        d.close()
        return jsonify(error="unknown signer"), 403
    canon = "&".join("{}={}".format(k, v) for k, v in pairs if k != "sig")
    expect = hmac.new(key_row["api_key"].encode(), canon.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expect, str(params_first.get("sig", ""))):
        d.close()
        return jsonify(error="bad signature"), 403

    action = obj.get("action")
    if action == "statement":
        rows = d.execute(
            "SELECT delta, note, ts FROM ledger WHERE user=? ORDER BY id",
            (obj.get("from"),),
        ).fetchall()
        d.close()
        return jsonify(user=obj.get("from"), rows=[dict(r) for r in rows])

    if action == "transfer":
        try:
            amount = int(obj.get("amount"))
        except (TypeError, ValueError):
            amount = -1
        note = str(obj.get("note", ""))[:120]
        if amount <= 0:
            d.close()
            return jsonify(error="amount must be positive"), 400
        md = mdb()
        src = md.execute("SELECT * FROM users WHERE username=?", (obj.get("from"),)).fetchone()
        dst = md.execute("SELECT * FROM users WHERE username=?", (obj.get("to"),)).fetchone()
        if not src or not dst:
            md.close()
            d.close()
            return jsonify(error="unknown account"), 404
        cur = md.execute(
            "UPDATE users SET balance = balance - ? WHERE id=? AND balance >= ?",
            (amount, src["id"], amount),
        )
        if cur.rowcount == 0:
            md.close()
            d.close()
            return jsonify(error="insufficient funds"), 402
        md.execute("UPDATE users SET balance = balance + ? WHERE id=?", (amount, dst["id"]))
        md.commit()
        md.close()
        ledger_post(d, src["username"], -amount, "transfer to %s: %s" % (dst["username"], note))
        ledger_post(d, dst["username"], amount, "transfer from %s: %s" % (src["username"], note))
        d.commit()
        d.close()
        return jsonify(ok=True)

    d.close()
    return jsonify(error="unknown action"), 400

@app.route("/export/token", methods=["POST"])
def export_token():
    u = current_user()
    if not u:
        return jsonify(error="auth required"), 401
    return jsonify(token=_issue_export_token(u["username"]))

def _system_report():
    d = edb()
    flags = d.execute("SELECT * FROM report_flags ORDER BY id").fetchall()
    d.close()
    md = mdb()
    total = md.execute("SELECT COUNT(*) AS c FROM users").fetchone()
    md.close()
    return jsonify(
        scope="system",
        users=total["c"],
        flags=[{"id": f["id"], "flag": f["flag"]} for f in flags],
    )

@app.route("/export/report", methods=["GET"])
def export_report():
    if request.headers.get("X-Internal-Secret") == INTERNAL_SECRET:
        return _system_report()

    tok = request.args.get("token", "")
    auth = request.headers.get("Authorization", "")
    if not tok and auth.startswith("Bearer "):
        tok = auth[7:]
    parts = _read_export_token(tok) if tok else None
    if not parts:
        return jsonify(error="invalid token"), 401
    if parts.get("a") == "1":
        return _system_report()
    md = mdb()
    rep = None
    u = md.execute("SELECT * FROM users WHERE username=?", (parts.get("u"),)).fetchone()
    if u:
        sales = md.execute("SELECT COUNT(*) AS c FROM listings WHERE seller=?", (u["id"],)).fetchone()
        buys = md.execute("SELECT COUNT(*) AS c FROM purchases WHERE buyer=?", (u["id"],)).fetchone()
        rep = {"user": u["username"], "listings": sales["c"], "purchases": buys["c"]}
    md.close()
    if not rep:
        return jsonify(error="unknown user"), 404
    return jsonify(rep)

@app.route("/internal/credit", methods=["POST"])
def internal_credit():
    if request.headers.get("X-Internal-Secret") != INTERNAL_SECRET:
        return jsonify(error="forbidden"), 403
    data = form_or_json()
    username = data.get("username", "")
    try:
        amount = int(data.get("amount", 0))
    except (TypeError, ValueError):
        amount = 0
    note = str(data.get("note", ""))[:200]
    d = mdb()
    u = d.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if not u or amount <= 0:
        d.close()
        return jsonify(error="bad request"), 400
    d.execute("UPDATE users SET balance = balance + ? WHERE id=?", (amount, u["id"]))
    d.commit()
    d.close()
    ld = ldb()
    ledger_post(ld, username, amount, note or "credit adjustment")
    ld.commit()
    ld.close()
    return jsonify(ok=True)

@app.route("/internal/report/flags", methods=["POST"])
def internal_report_flag():
    if request.headers.get("X-Internal-Secret") != INTERNAL_SECRET:
        return jsonify(error="forbidden"), 403
    flag = (form_or_json() or {}).get("flag", "")
    if not flag:
        return jsonify(error="flag required"), 400
    d = edb()
    cur = d.execute("INSERT INTO report_flags(flag) VALUES(?)", (flag,))
    d.commit()
    nid = cur.lastrowid
    d.close()
    return jsonify(id=nid)

@app.route("/health", methods=["GET"])
def health():
    return jsonify(ok=True)

if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=PORT)

import os
import re
import json
import uuid
import time
import hmac
import hashlib
import base64
import sqlite3
import urllib.request
import urllib.parse
from flask import Flask, request, jsonify, g, Response

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

@app.before_request
def _enforce_body_limit():
    _cl = request.content_length
    if _cl is not None and _cl > app.config["MAX_CONTENT_LENGTH"]:
        from flask import abort
        abort(413)
PORT = int(os.environ.get("SRH_PORT", 5000))
DB_PATH = os.environ.get("SRH_DB", "/tmp/srh.db")
VAULT_DIR = os.environ.get("SRH_VAULT_DIR", "/tmp/srh_vault")
MEDIA_DIR = os.environ.get("SRH_MEDIA_DIR", "/tmp")
VAULT_MASTER_SECRET = os.environ.get("VAULT_MASTER_SECRET", "srh_vault_master_hmac_secret")
CHECKER_SECRET = os.environ.get("CHECKER_SECRET", "srh_checker_internal_auth_x9k2")

os.makedirs(VAULT_DIR, exist_ok=True)
os.makedirs(MEDIA_DIR, exist_ok=True)

def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DB_PATH)
        db.row_factory = sqlite3.Row
    return db

@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

def init_db():
    with app.app_context():
        db = get_db()
        db.execute("""
            CREATE TABLE IF NOT EXISTS vault_records (
                id TEXT PRIMARY KEY,
                filename TEXT,
                storage_key TEXT,
                content TEXT
            )
        """)
        db.commit()

INDEX_HTML = """
<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Student Research Hub — Web Platform</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
  <style>
    :root {
      --bg: #090d16;
      --card-bg: #111827;
      --card-border: #1f2937;
      --accent: #3b82f6;
      --accent-glow: rgba(59, 130, 246, 0.3);
      --success: #10b981;
      --warning: #f59e0b;
      --danger: #ef4444;
      --purple: #8b5cf6;
      --text: #e5e7eb;
      --text-muted: #9ca3af;
      --text-bright: #ffffff;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: 'Plus Jakarta Sans', sans-serif; }
    body { background: var(--bg); color: var(--text); min-height: 100vh; display: flex; flex-direction: column; }

    header {
      background: rgba(17, 24, 39, 0.85);
      backdrop-filter: blur(12px);
      border-bottom: 1px solid var(--card-border);
      padding: 1rem 2rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      position: sticky;
      top: 0;
      z-index: 100;
    }
    .brand { display: flex; align-items: center; gap: 0.75rem; }
    .brand-icon {
      background: linear-gradient(135deg, #3b82f6, #8b5cf6);
      width: 42px; height: 42px; border-radius: 12px;
      display: flex; align-items: center; justify-content: center;
      font-size: 1.35rem; font-weight: 800; color: white;
      box-shadow: 0 0 20px rgba(59, 130, 246, 0.4);
    }
    .brand-text h1 { font-size: 1.2rem; font-weight: 800; color: var(--text-bright); }
    .brand-text p { font-size: 0.75rem; color: var(--text-muted); }
    .status-badge {
      display: flex; align-items: center; gap: 0.5rem;
      background: rgba(16, 185, 129, 0.1); border: 1px solid rgba(16, 185, 129, 0.3);
      padding: 0.4rem 0.85rem; border-radius: 9999px; font-size: 0.8rem; color: var(--success);
      font-weight: 700;
    }
    .status-dot { width: 8px; height: 8px; background: var(--success); border-radius: 50%; box-shadow: 0 0 8px var(--success); }

    main { flex: 1; padding: 2rem; max-width: 1300px; margin: 0 auto; width: 100%; }

    .nav-tabs {
      display: flex; gap: 0.75rem; margin-bottom: 2rem;
      border-bottom: 1px solid var(--card-border); padding-bottom: 1rem;
      overflow-x: auto;
    }
    .tab-btn {
      background: #1e293b; border: 1px solid var(--card-border); color: var(--text-muted);
      padding: 0.7rem 1.35rem; border-radius: 10px; font-weight: 600; cursor: pointer;
      display: flex; align-items: center; gap: 0.5rem; transition: all 0.2s;
    }
    .tab-btn:hover { background: #334155; color: var(--text-bright); }
    .tab-btn.active {
      background: linear-gradient(135deg, rgba(59, 130, 246, 0.25), rgba(139, 92, 246, 0.25));
      border-color: var(--accent); color: var(--text-bright);
      box-shadow: 0 0 18px var(--accent-glow);
    }

    .tab-content { display: none; }
    .tab-content.active { display: block; animation: fadeIn 0.3s ease; }

    @keyframes fadeIn { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: translateY(0); } }

    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 1.5rem; }

    .card {
      background: var(--card-bg); border: 1px solid var(--card-border);
      border-radius: 14px; padding: 1.5rem; display: flex; flex-direction: column; gap: 1rem;
      box-shadow: 0 4px 20px rgba(0,0,0,0.2);
    }
    .card h2 { font-size: 1.15rem; color: var(--text-bright); font-weight: 700; display: flex; align-items: center; gap: 0.5rem; }
    .card p { font-size: 0.85rem; color: var(--text-muted); line-height: 1.5; }

    .form-group { display: flex; flex-direction: column; gap: 0.4rem; }
    label { font-size: 0.8rem; font-weight: 600; color: var(--text-muted); }
    input, textarea, select {
      background: #0b1120; border: 1px solid #334155; border-radius: 8px;
      padding: 0.65rem 0.85rem; color: var(--text-bright); font-size: 0.9rem;
      outline: none; transition: border-color 0.2s;
    }
    input:focus, textarea:focus { border-color: var(--accent); box-shadow: 0 0 8px var(--accent-glow); }
    textarea { resize: vertical; min-height: 80px; font-family: 'JetBrains Mono', monospace; font-size: 0.85rem; }

    button.btn {
      background: var(--accent); color: white; border: none; border-radius: 8px;
      padding: 0.7rem 1.35rem; font-weight: 700; cursor: pointer; transition: all 0.2s;
      display: inline-flex; align-items: center; justify-content: center; gap: 0.5rem;
    }
    button.btn:hover { filter: brightness(1.15); transform: translateY(-1px); box-shadow: 0 4px 14px var(--accent-glow); }
    button.btn:active { transform: translateY(0); }
    button.btn-secondary { background: #1e293b; border: 1px solid #334155; color: var(--text); }
    button.btn-secondary:hover { background: #334155; }
    button.btn-purple { background: linear-gradient(135deg, #6366f1, #8b5cf6); }

    .output-box {
      background: #030712; border: 1px solid #1f2937; border-radius: 8px;
      padding: 0.85rem; font-family: 'JetBrains Mono', monospace; font-size: 0.8rem;
      color: #38bdf8; min-height: 60px; max-height: 220px; overflow-y: auto; white-space: pre-wrap; word-break: break-all;
    }

    footer {
      border-top: 1px solid var(--card-border); padding: 1.5rem 2rem;
      text-align: center; font-size: 0.8rem; color: var(--text-muted);
      background: rgba(17, 24, 39, 0.5);
    }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <div class="brand-icon">🎓</div>
      <div class="brand-text">
        <h1>Student Research Hub (SRH)</h1>
        <p>Research Management Platform</p>
      </div>
    </div>
    <div class="status-badge">
      <div class="status-dot"></div>
      SERVICE RUNNING
    </div>
  </header>

  <main>
    <div class="nav-tabs">
      <button class="tab-btn active" onclick="showTab('tab-media')">🎬 Media Publisher</button>
      <button class="tab-btn" onclick="showTab('tab-vault')">👑 Research Vault</button>
    </div>

    <div id="tab-media" class="tab-content active">
      <div class="grid-2">
        <div class="card">
          <h2>🎬 Publish Internal Media</h2>
          <p>Xuất bản tệp media vào phân vùng nội bộ để các module khác truy cập.</p>
          <div class="form-group">
            <label>Token Định Danh</label>
            <input type="text" id="m-token" value="media_sample_001">
          </div>
          <div class="form-group">
            <label>Nội dung Media Content</label>
            <textarea id="m-content">Deep Learning Subtitle Stream 2026</textarea>
          </div>
          <button class="btn" onclick="mediaPublish()">Xuất bản (POST /media/publish)</button>
          <div class="output-box" id="m-pub-res">// Publish output</div>
        </div>

        <div class="card">
          <h2>🌐 Fetch Remote Metadata</h2>
          <p>Tải dữ liệu metadata từ URL từ xa để tích hợp nội dung nghiên cứu.</p>
          <div class="form-group">
            <label>Target URL</label>
            <input type="text" id="m-url" value="https://example.com/metadata">
          </div>
          <button class="btn btn-purple" onclick="mediaFetch()">Fetch Remote Media (POST /media/fetch)</button>
          <div class="output-box" id="m-fetch-res">// Fetch output</div>
        </div>
      </div>
    </div>

    <div id="tab-vault" class="tab-content">
      <div class="grid-2">
        <div class="card">
          <h2>🎯 Direct Vault Access</h2>
          <p>Truy cập trực tiếp kho lưu trữ bằng chữ ký xác thực tích hợp.</p>
          <div class="form-group">
            <label>Record ID</label>
            <input type="text" id="v-dir-id" value="vault_boss_rec_1">
          </div>
          <div class="form-group">
            <label>Timestamp (ts)</label>
            <input type="text" id="v-dir-ts" value="">
          </div>
          <div class="form-group">
            <label>MAC Signature</label>
            <input type="text" id="v-dir-mac" placeholder="MAC...">
          </div>
          <button class="btn btn-secondary" onclick="vaultDirect()">Direct Access (GET /vault/direct_access)</button>
          <div class="output-box" id="v-dir-res">// Direct output</div>
        </div>
      </div>
    </div>
  </main>

  <footer>
    Hola workspace · Research Hub &copy; 2026
  </footer>

  <script>
    function showTab(tabId) {
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));
      event.target.classList.add('active');
      document.getElementById(tabId).classList.add('active');
    }

    async function mediaPublish() {
      const tok = document.getElementById('m-token').value;
      const cnt = document.getElementById('m-content').value;
      const res = await fetch('/media/publish', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({token: tok, content: cnt})
      });
      const data = await res.json();
      document.getElementById('m-pub-res').textContent = JSON.stringify(data, null, 2);
    }

    async function mediaFetch() {
      const url = document.getElementById('m-url').value;
      const res = await fetch('/media/fetch', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({url: url})
      });
      const data = await res.json();
      document.getElementById('m-fetch-res').textContent = JSON.stringify(data, null, 2);
    }

    async function vaultDirect() {
      const id = document.getElementById('v-dir-id').value;
      const ts = document.getElementById('v-dir-ts').value;
      const mac = document.getElementById('v-dir-mac').value;
      const res = await fetch(`/vault/direct_access?id=${encodeURIComponent(id)}&ts=${encodeURIComponent(ts)}&mac=${encodeURIComponent(mac)}`);
      const data = await res.json();
      document.getElementById('v-dir-res').textContent = JSON.stringify(data, null, 2);
    }
  </script>
</body>
</html>
"""

@app.route('/', methods=['GET'])
def index():
    return Response(INDEX_HTML, mimetype='text/html')

@app.route('/internal/media/flag/<token>', methods=['GET'])
def internal_media_flag(token):

    remote_ip = request.remote_addr
    checker_auth = request.headers.get("X-Internal-Secret", "")

    if remote_ip in ("127.0.0.1", "::1") or (checker_auth and checker_auth == CHECKER_SECRET):
        filepath = os.path.join(MEDIA_DIR, f"media_{token}.txt")
        if os.path.exists(filepath):
            with open(filepath, "r") as f:
                flag_data = f.read().strip()
            storage_key = hmac.new(
                VAULT_MASTER_SECRET.encode(),
                f"media_storage_{token}".encode(),
                hashlib.sha256
            ).hexdigest()[:24]
            return jsonify({
                "status": "SUCCESS",
                "content": flag_data,
                "vault_storage_key": f"storage_sec_{storage_key}"
            })
        return jsonify({"error": "Flag token not found"}), 404
    return jsonify({"error": "Access restricted to loopback interface only"}), 403

@app.route('/media/publish', methods=['POST'])
def media_publish():

    data = request.json or {}
    token = os.path.basename(str(data.get("token", str(uuid.uuid4()))))
    content = data.get("content", "")

    filepath = os.path.join(MEDIA_DIR, f"media_{token}.txt")
    with open(filepath, "w") as f:
        f.write(content)

    return jsonify({"token": token, "status": "published"})

@app.route('/media/fetch', methods=['POST'])
def media_fetch():
    data = request.json or {}
    target_url = data.get("url", "").strip()
    if not target_url: return jsonify({"error": "Missing URL"}), 400

    parsed = urllib.parse.urlparse(target_url)
    hostname = (parsed.hostname or "").lower()

    blacklist = ["127.0.0.1", "localhost", "0.0.0.0"]
    if hostname in blacklist:
        return jsonify({"error": "Forbidden host"}), 403

    try:
        req = urllib.request.Request(target_url, headers={"User-Agent": "SRH-MediaBot/2.0"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            content_type = resp.headers.get("Content-Type", "")
            raw = resp.read(4096).decode('utf-8', errors='ignore')
            if "application/json" in content_type:
                try: return jsonify(json.loads(raw))
                except Exception: pass
            return jsonify({"fetched_data": raw})
    except Exception as e:
        return jsonify({"error": f"Failed to fetch remote media: {str(e)}"}), 500

@app.route('/vault/upload', methods=['POST'])
def vault_upload():

    master_key = request.headers.get("X-Vault-Master", "")
    if master_key != VAULT_MASTER_SECRET:
        return jsonify({"error": "Unauthorized"}), 403
    data = request.json or {}
    record_id = data.get("id", str(uuid.uuid4()))
    content = data.get("content", "")
    storage_key = data.get("storage_key", "sec_storage_alpha")
    delegation_token = data.get("delegation_token", "del_token_default")
    signing_secret = data.get("signing_secret", "sign_sec_default")

    filename = f"report_{os.path.basename(str(record_id))}.dat"
    filepath = os.path.join(VAULT_DIR, filename)
    with open(filepath, "w") as f:
        f.write(content)

    db = get_db()
    db.execute("INSERT OR REPLACE INTO vault_records (id, filename, storage_key, content) VALUES (?, ?, ?, ?)",
               (record_id, filename, storage_key, content))
    db.commit()

    return jsonify({
        "status": "STORED",
        "id": record_id,
        "filename": filename,
        "storage_key": storage_key,
        "delegation_token": delegation_token,
        "signing_secret": signing_secret
    })

@app.route('/vault/export', methods=['POST'])
def vault_export():
    data = request.json or {}
    record_id = data.get("id", "")

    db = get_db()
    row = db.execute("SELECT * FROM vault_records WHERE id=?", (record_id,)).fetchone()
    if not row:
        return jsonify({"error": "Vault record not found"}), 404

    master_key = request.headers.get("X-Vault-Master", "")
    if master_key == VAULT_MASTER_SECRET:
        filepath = os.path.join(VAULT_DIR, row["filename"])
        if os.path.exists(filepath):
            with open(filepath, "r") as f:
                flag = f.read().strip()
            return jsonify({"status": "UNLOCKED", "id": record_id, "content": flag})

    return jsonify({"error": "Vault export denied: invalid master key"}), 403

@app.route('/vault/direct_access', methods=['GET'])
def vault_direct_access():
    record_id = request.args.get("id", "")
    timestamp = request.args.get("ts", "")
    mac = request.args.get("mac", "")

    if not record_id or not timestamp or not mac:
        return jsonify({"error": "Missing id, ts, or mac parameter"}), 400

    expected_mac = hashlib.md5(f"srh_vault_{record_id}_{timestamp}".encode()).hexdigest()
    if hmac.compare_digest(expected_mac, mac):
        db = get_db()
        row = db.execute("SELECT * FROM vault_records WHERE id=?", (record_id,)).fetchone()
        if row:
            filepath = os.path.join(VAULT_DIR, row["filename"])
            with open(filepath, "r") as f:
                return jsonify({"status": "UNLOCKED", "content": f.read().strip()})
        return jsonify({"error": "Record not found"}), 404

    return jsonify({"error": "Direct access forbidden: Invalid MAC signature"}), 403

@app.route('/health', methods=['GET'])
def health():
    return jsonify({"status": "OK", "version": "2.1-hardened"}), 200

if __name__ == '__main__':
    init_db()
    app.run(host='0.0.0.0', port=PORT)

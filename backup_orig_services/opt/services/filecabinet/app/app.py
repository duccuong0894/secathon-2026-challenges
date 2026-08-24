import os
import threading

from flask import Flask, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

import auth
import storage
import ui

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024

@app.before_request
def _enforce_body_limit():
    _cl = request.content_length
    if _cl is not None and _cl > app.config["MAX_CONTENT_LENGTH"]:
        from flask import abort
        abort(413)

_approvals = set()
_approvals_lock = threading.Lock()

@app.errorhandler(Exception)
def handle_error(e):
    code = getattr(e, "code", 500)
    if not isinstance(code, int):
        code = 500
    return jsonify(error="request failed"), code

def require_auth():
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    token = header[len("Bearer "):]
    try:
        payload = auth.read_session_token(token)
    except auth.InvalidToken:
        return None
    return storage.get_user_by_id(payload.get("uid"))

@app.route("/health", methods=["GET"])
def health():
    return jsonify(status="ok")

@app.route("/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    if not username or not password or "/" in username or username in (".", ".."):
        return jsonify(error="invalid username or password"), 400
    if storage.get_user_by_username(username):
        return jsonify(error="username taken"), 409
    storage.create_user(username, generate_password_hash(password))
    return jsonify(ok=True), 201

@app.route("/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    username = data.get("username") or ""
    password = data.get("password") or ""
    user = storage.get_user_by_username(username)
    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify(error="invalid credentials"), 401
    token = auth.issue_session_token(user["id"], user["username"])
    return jsonify(token=token)

@app.route("/upload", methods=["POST"])
def upload():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    data = request.get_json(silent=True) or {}
    name = os.path.basename(data.get("name") or "")
    content = data.get("content", "")
    if not name:
        return jsonify(error="name required"), 400
    base = storage.ensure_user_dir(user["username"])

    path = os.path.join(base, name)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    except OSError:
        return jsonify(error="cannot write through a link"), 400
    with os.fdopen(fd, "w") as fh:
        fh.write(content)
    return jsonify(ok=True), 201

@app.route("/alias", methods=["POST"])
def alias():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    data = request.get_json(silent=True) or {}
    name = os.path.basename(data.get("name") or "")
    target = data.get("target") or ""
    if not name or not target:
        return jsonify(error="name and target required"), 400
    base = storage.ensure_user_dir(user["username"])
    link_path = os.path.join(base, name)
    if os.path.islink(link_path) or os.path.exists(link_path):
        os.remove(link_path)
    os.symlink(target, link_path)
    return jsonify(ok=True), 201

@app.route("/download", methods=["GET"])
def download():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    filename = request.args.get("file", "")
    base = os.path.realpath(storage.ensure_user_dir(user["username"]))
    root = os.path.realpath(storage.users_root())
    path = os.path.join(base, filename)
    real = os.path.realpath(path)
    if not (real == root or real.startswith(root + os.sep)):
        return jsonify(error="forbidden"), 403
    if not os.path.isfile(path):
        return jsonify(error="not found"), 404
    with open(path, "r") as fh:
        return jsonify(name=filename, content=fh.read())

@app.route("/publish/stage", methods=["POST"])
def publish_stage():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    data = request.get_json(silent=True) or {}
    name = os.path.basename(data.get("name") or "")
    if not name:
        return jsonify(error="name required"), 400
    base = os.path.realpath(storage.ensure_user_dir(user["username"]))
    src = os.path.join(base, name)
    real = os.path.realpath(src)
    if not (real == base or real.startswith(base + os.sep)) or not os.path.isfile(real):
        return jsonify(error="document not eligible"), 400
    with _approvals_lock:
        _approvals.add((user["username"], name))
    return jsonify(ok=True, staged=name)

@app.route("/publish/commit", methods=["POST"])
def publish_commit():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    data = request.get_json(silent=True) or {}
    name = os.path.basename(data.get("name") or "")
    with _approvals_lock:
        approved = (user["username"], name) in _approvals
    if not approved:
        return jsonify(error="document not staged"), 409
    base = os.path.realpath(storage.ensure_user_dir(user["username"]))
    src = os.path.join(base, name)
    with open(src, "r") as fh:
        content = fh.read()
    dest = os.path.join(storage.published_root(), f"{user['username']}__{name}")

    dfd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    with os.fdopen(dfd, "w") as fh:
        fh.write(content)
    return jsonify(ok=True, published=name, content=content)

@app.route("/files", methods=["GET"])
def list_files():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    return jsonify(files=storage.list_user_files(user["username"]))

_BODY = """
<div id="auth" class="auth-wrap"><div class="auth card">
  <div class="mark"></div><h2>Filecabinet</h2>
  <p class="sub" style="margin:4px 0 16px">Shared internal document cabinet</p>
  <div class="tabs"><button id="tLogin" class="on" onclick="mode('login')">Sign in</button>
    <button id="tReg" onclick="mode('register')">Create account</button></div>
  <div class="field"><label>Username</label><input id="au" autocomplete="username"></div>
  <div class="field"><label>Password</label><input id="ap" type="password" autocomplete="current-password"></div>
  <button class="btn" style="width:100%;justify-content:center" id="ago" onclick="submitAuth()">Sign in</button>
  <div class="err" id="aerr"></div>
</div></div>
<div id="main" style="display:none">
  <div class="row"><div><h2>Your documents</h2><div class="sub">Upload, download &amp; publish</div></div>
    <button class="btn" onclick="toggleUp()">Upload</button></div>
  <div id="upbox" class="card" style="display:none;margin-bottom:16px">
    <div class="field"><label>File name</label><input id="fname" placeholder="report.txt"></div>
    <div class="field"><label>Content</label><textarea id="fcontent" placeholder="File contents…"></textarea></div>
    <button class="btn" onclick="upload()">Save file</button>
  </div>
  <div id="viewer" class="card" style="display:none;margin-bottom:16px">
    <div class="row" style="margin:0 0 8px"><h3 id="vtitle" style="font-size:1rem">File</h3>
      <button class="btn ghost" onclick="closeView()">Close</button></div>
    <div id="vbody" style="white-space:pre-wrap;font-family:var(--mono);font-size:.8125rem"></div>
  </div>
  <div id="files" class="tablewrap"></div>
</div>
"""
_JS = """
let tok=localStorage.getItem('fc_tok'),MODE='login';
const $=id=>document.getElementById(id);
const esc=s=>(''+(s==null?'':s)).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function mode(m){MODE=m;$('tLogin').classList.toggle('on',m==='login');
  $('tReg').classList.toggle('on',m==='register');$('ago').textContent=m==='login'?'Sign in':'Create account';}
async function api(method,path,body){const r=await fetch((window.__BASE__||'')+path,{method,headers:{'Content-Type':'application/json',
  'Accept':'application/json',...(tok?{'Authorization':'Bearer '+tok}:{})},body:body?JSON.stringify(body):undefined});
  let j={};try{j=await r.json();}catch(e){}return {ok:r.ok,status:r.status,j};}
async function submitAuth(){$('aerr').textContent='';const u=$('au').value.trim(),p=$('ap').value;
  if(!u||!p){$('aerr').textContent='Enter a username and password.';return;}
  if(MODE==='register'){const r=await api('POST','/register',{username:u,password:p});
    if(!r.ok&&r.status!==409){$('aerr').textContent=r.j.error||'Could not create account.';return;}}
  const r=await api('POST','/login',{username:u,password:p});
  if(!r.ok){$('aerr').textContent=r.j.error||'Wrong username or password.';return;}
  tok=r.j.token;localStorage.setItem('fc_tok',tok);localStorage.setItem('fc_user',u);enter(u);}
function enter(u){$('auth').style.display='none';$('main').style.display='block';
  $('ua').textContent=(u||'Y')[0].toUpperCase();$('un').textContent=u||'You';$('ur').textContent='signed in';load();}
async function load(){const r=await api('GET','/files');const fs=(r.j&&r.j.files)||[];
  if(!r.ok){logout();return;}
  if(!fs.length){$('files').innerHTML='<div class="empty">No documents yet — upload your first.</div>';return;}
  $('files').innerHTML='<table><thead><tr><th>Name</th><th>Size</th><th style="text-align:right">Actions</th></tr></thead><tbody>'+
    fs.map(f=>`<tr><td>${esc(f.name)}</td><td class="num">${f.size} B</td>
      <td style="text-align:right;white-space:nowrap">
      <button class="btn ghost" style="padding:6px 10px" onclick="view('${esc(f.name)}')">View</button>
      <button class="btn ghost" style="padding:6px 10px" onclick="publish('${esc(f.name)}')">Publish</button></td></tr>`).join('')+
    '</tbody></table>';}
async function view(name){const r=await api('GET','/download?file='+encodeURIComponent(name));if(!r.ok)return;
  $('vtitle').textContent=name;$('vbody').textContent=r.j.content;$('viewer').style.display='block';
  $('viewer').scrollIntoView({behavior:'smooth',block:'nearest'});}
function closeView(){$('viewer').style.display='none';}
function toggleUp(){const b=$('upbox');b.style.display=b.style.display==='none'?'block':'none';}
async function upload(){const n=$('fname').value.trim(),c=$('fcontent').value;if(!n)return;
  const r=await api('POST','/upload',{name:n,content:c});if(r.ok){$('fname').value='';$('fcontent').value='';$('upbox').style.display='none';load();}
  else{alert(r.j.error||'Upload failed.');}}
async function publish(name){const s=await api('POST','/publish/stage',{name});if(!s.ok){alert(s.j.error||'Cannot stage.');return;}
  const c=await api('POST','/publish/commit',{name});if(c.ok){alert('Published '+name);}else{alert(c.j.error||'Cannot publish.');}}
function logout(){localStorage.removeItem('fc_tok');tok=null;location.reload();}
if(tok){(async()=>{const r=await api('GET','/files');if(r.ok){enter(localStorage.getItem('fc_user')||'You');}else{tok=null;localStorage.removeItem('fc_tok');}})();}
"""

@app.route("/", methods=["GET"])
def home():
    return ui.shell("files", "Filecabinet", "Your documents", _BODY, _JS)

if __name__ == "__main__":
    storage.init_db()
    port = int(os.environ.get("PORT", "5003"))
    app.run(host="0.0.0.0", port=port, threaded=True, debug=False)

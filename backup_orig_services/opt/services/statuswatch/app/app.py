import hmac
import io
import json
import os
import resource
import select
import signal
import time
import xml.sax
from xml.sax.handler import feature_external_ges

from flask import Flask, jsonify, request
from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment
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

def read_report_secret(name):
    allowed = {"flag"}
    if name not in allowed:
        raise ValueError("unknown secret")
    value = storage.get_secret(name)
    if value is None:
        raise ValueError("secret not set")
    return value

_env = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)
_env.globals.clear()
_env.globals["read_report_secret"] = read_report_secret

_RENDER_CPU_SECONDS = 2
_RENDER_WALL_SECONDS = 4
_RENDER_MAX_OUTPUT = 256 * 1024


def render_sandboxed(tmpl_src):
    r_fd, w_fd = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(r_fd)
        try:
            resource.setrlimit(resource.RLIMIT_CPU,
                               (_RENDER_CPU_SECONDS, _RENDER_CPU_SECONDS + 1))
            out = _env.from_string(tmpl_src).render()
            payload = b"\x01" + out.encode("utf-8", "replace")[:_RENDER_MAX_OUTPUT]
        except BaseException:
            payload = b"\x00"
        try:
            os.write(w_fd, payload)
        except OSError:
            pass
        os._exit(0)

    os.close(w_fd)
    chunks, ok, deadline = [], True, time.monotonic() + _RENDER_WALL_SECONDS
    total = 0
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                ok = False
                break
            rlist, _, _ = select.select([r_fd], [], [], remaining)
            if not rlist:
                ok = False
                break
            b = os.read(r_fd, 65536)
            if not b:
                break
            chunks.append(b)
            total += len(b)
            if total > _RENDER_MAX_OUTPUT + 1:
                ok = False
                break
    finally:
        os.close(r_fd)
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.waitpid(pid, 0)

    data = b"".join(chunks)
    if not ok or not data or data[:1] != b"\x01":
        raise RuntimeError("render failed")
    return data[1:].decode("utf-8", "replace")

def _checker_secret():
    path = os.environ.get("STATUSWATCH_CHECKER_SECRET_FILE",
                          "/etc/ctf-gameserver/statuswatch_checker.secret")
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return os.environ.get("STATUSWATCH_CHECKER_SECRET", "dev-checker-secret")

@app.errorhandler(Exception)
def handle_error(e):
    code = getattr(e, "code", 500)
    if not isinstance(code, int):
        code = 500
    return jsonify(error="request failed"), code

@app.route("/internal/flag", methods=["POST"])
def internal_set_flag():
    if not hmac.compare_digest(request.headers.get("X-Checker-Secret", ""), _checker_secret()):
        return jsonify(error="forbidden"), 403
    data = request.get_json(silent=True) or {}
    flag = data.get("flag") or ""
    if not flag:
        return jsonify(error="flag required"), 400

    storage.set_secret("flag", flag)
    path = storage.system_report_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(flag)

    try:
        hist = json.loads(storage.get_secret("flag_history") or "[]")
    except ValueError:
        hist = []
    hist = ([flag] + hist)[:16]
    storage.set_secret("flag_history", json.dumps(hist))
    return jsonify(ok=True), 200

@app.route("/internal/flag", methods=["GET"])
def internal_get_flag():
    if not hmac.compare_digest(request.headers.get("X-Checker-Secret", ""), _checker_secret()):
        return jsonify(error="forbidden"), 403
    try:
        hist = json.loads(storage.get_secret("flag_history") or "[]")
    except ValueError:
        hist = []
    return jsonify(flags=hist)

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
    if not username or not password:
        return jsonify(error="username and password required"), 400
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

@app.route("/reports/upload", methods=["POST"])
def reports_upload():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    xml_bytes = request.get_data() or b""

    collected = []
    _MAX_CHARS = 512 * 1024
    _seen = {"n": 0}

    class _Handler(xml.sax.ContentHandler):
        def characters(self, content):
            _seen["n"] += len(content)
            if _seen["n"] > _MAX_CHARS:
                raise ValueError("report too large")
            collected.append(content)

    parser = xml.sax.make_parser()
    parser.setFeature(feature_external_ges, True)
    parser.setContentHandler(_Handler())
    try:
        parser.parse(io.BytesIO(xml_bytes))
    except Exception:
        return jsonify(error="could not parse report"), 400

    text = "".join(collected).strip()
    report_id = storage.create_report(user["username"], "Uploaded report", text)
    return jsonify(ok=True, id=report_id), 201

@app.route("/reports/<int:report_id>", methods=["GET"])
def reports_get(report_id):
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    report = storage.get_report(report_id)
    if report is None:
        return jsonify(error="not found"), 404
    return jsonify(id=report["id"], title=report["title"], body=report["body"])

@app.route("/reports", methods=["POST"])
def reports_create():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    data = request.get_json(silent=True) or {}
    title = data.get("title") or ""
    body = data.get("body") or ""
    report_id = storage.create_report(user["username"], title, body)
    return jsonify(ok=True, id=report_id), 201

@app.route("/reports/<int:report_id>/render", methods=["GET"])
def reports_render(report_id):
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    report = storage.get_report(report_id)
    if report is None:
        return jsonify(error="not found"), 404
    try:
        tmpl_src = "<h1>" + report["title"] + "</h1>\n<div>" + report["body"] + "</div>"
        rendered = render_sandboxed(tmpl_src)
    except Exception:
        return jsonify(error="could not render report"), 400
    return jsonify(id=report["id"], html=rendered)

@app.route("/system/report", methods=["GET"])
def system_report():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    if not user["is_ops"]:
        return jsonify(error="forbidden"), 403
    path = storage.system_report_path()
    if not os.path.isfile(path):
        return jsonify(error="not found"), 404
    with open(path, "r") as fh:
        return jsonify(content=fh.read())

@app.route("/system/secret", methods=["GET"])
def system_secret():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    if not user["is_ops"]:
        return jsonify(error="forbidden"), 403
    name = request.args.get("name", "")
    value = storage.get_secret(name)
    if value is None:
        return jsonify(error="not found"), 404
    return jsonify(name=name, value=value)

@app.route("/reports", methods=["GET"])
def list_reports():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    return jsonify(reports=storage.list_reports_for_user(user["username"]))

_BODY = """
<div id="auth" class="auth-wrap"><div class="auth card">
  <div class="mark"></div><h2>Statuswatch</h2>
  <p class="sub" style="margin:4px 0 16px">Operational status reports</p>
  <div class="tabs"><button id="tLogin" class="on" onclick="mode('login')">Sign in</button>
    <button id="tReg" onclick="mode('register')">Create account</button></div>
  <div class="field"><label>Username</label><input id="au" autocomplete="username"></div>
  <div class="field"><label>Password</label><input id="ap" type="password" autocomplete="current-password"></div>
  <button class="btn" style="width:100%;justify-content:center" id="ago" onclick="submitAuth()">Sign in</button>
  <div class="err" id="aerr"></div>
</div></div>
<div id="main" style="display:none">
  <div class="row"><div><h2>Status reports</h2><div class="sub">Write &amp; render operational reports</div></div>
    <button class="btn" onclick="toggleNew()">New report</button></div>
  <div id="newbox" class="card" style="display:none;margin-bottom:16px">
    <div class="field"><label>Title</label><input id="rtitle" placeholder="Weekly ops — W32"></div>
    <div class="field"><label>Body</label><textarea id="rbody" placeholder="Report body…"></textarea></div>
    <button class="btn" onclick="saveReport()">Save report</button>
  </div>
  <div id="viewer" class="card" style="display:none;margin-bottom:16px">
    <div class="row" style="margin:0 0 8px"><h3 id="vtitle" style="font-size:1rem">Report</h3>
      <button class="btn ghost" onclick="closeView()">Close</button></div>
    <div class="sub" style="margin-bottom:6px">Rendered preview</div>
    <div id="vbody" class="card" style="background:var(--inset)"></div>
  </div>
  <div id="reports" class="grid g-cards"></div>
</div>
"""
_JS = """
let tok=localStorage.getItem('sw_tok'),MODE='login';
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
  tok=r.j.token;localStorage.setItem('sw_tok',tok);localStorage.setItem('sw_user',u);enter(u);}
function enter(u){$('auth').style.display='none';$('main').style.display='block';
  $('ua').textContent=(u||'Y')[0].toUpperCase();$('un').textContent=u||'You';$('ur').textContent='signed in';load();}
async function load(){const r=await api('GET','/reports');const rs=(r.j&&r.j.reports)||[];
  if(!r.ok){logout();return;}
  if(!rs.length){$('reports').innerHTML='<div class="empty">No reports yet — create your first.</div>';return;}
  $('reports').innerHTML=rs.map(x=>`<div class="note card" style="cursor:pointer" onclick="render(${x.id})">
    <h3 style="font-size:.95rem">${esc(x.title)||'Untitled'}</h3>
    <div class="sub" style="margin-top:6px">Report #${x.id} · click to render</div></div>`).join('');}
async function render(id){const r=await api('GET','/reports/'+id+'/render');
  if(!r.ok){alert('Could not render report.');return;}
  $('vtitle').textContent='Report #'+id;$('vbody').innerHTML=r.j.html;$('viewer').style.display='block';
  $('viewer').scrollIntoView({behavior:'smooth',block:'nearest'});}
function closeView(){$('viewer').style.display='none';}
function toggleNew(){const b=$('newbox');b.style.display=b.style.display==='none'?'block':'none';}
async function saveReport(){const t=$('rtitle').value.trim(),b=$('rbody').value;if(!t&&!b)return;
  const r=await api('POST','/reports',{title:t,body:b});if(r.ok){$('rtitle').value='';$('rbody').value='';$('newbox').style.display='none';load();}}
function logout(){localStorage.removeItem('sw_tok');tok=null;location.reload();}
if(tok){(async()=>{const r=await api('GET','/reports');if(r.ok){enter(localStorage.getItem('sw_user')||'You');}else{tok=null;localStorage.removeItem('sw_tok');}})();}
"""

@app.route("/", methods=["GET"])
def home():
    return ui.shell("status", "Statuswatch", "Status reports", _BODY, _JS)

if __name__ == "__main__":
    storage.init_db()
    port = int(os.environ.get("PORT", "5004"))
    app.run(host="0.0.0.0", port=port, threaded=True, debug=False)

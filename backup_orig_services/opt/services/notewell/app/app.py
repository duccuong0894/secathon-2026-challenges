import os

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

INTERNAL_TOKEN = os.environ.get("NOTEWELL_INTERNAL_TOKEN", "dev-only-integration-token")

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
        return auth.read_session_token(token)
    except auth.InvalidToken:
        return None

def get_effective_identity(payload):
    view_as = request.headers.get("X-View-As")
    if view_as is None:
        return payload
    try:
        uid = int(view_as)
    except ValueError:
        return payload
    user = storage.get_user_by_id(uid)
    if user is None:
        return payload
    return {"uid": user["id"], "username": user["username"], "admin": bool(user["is_admin"])}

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
    storage.create_user(username, generate_password_hash(password), is_admin=False)
    return jsonify(ok=True), 201

@app.route("/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    username = data.get("username") or ""
    password = data.get("password") or ""
    user = storage.get_user_by_username(username)
    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify(error="invalid credentials"), 401
    token = auth.issue_session_token(user["id"], user["username"], bool(user["is_admin"]))
    return jsonify(token=token)

@app.route("/notes", methods=["POST"])
def create_note():
    payload = require_auth()
    if payload is None:
        return jsonify(error="unauthorized"), 401
    data = request.get_json(silent=True) or {}
    content = data.get("content") or ""
    if not content:
        return jsonify(error="content required"), 400
    shared_usernames = data.get("shared_with") or []
    shared_ids = []
    for uname in shared_usernames:
        u = storage.get_user_by_username(uname)
        if u:
            shared_ids.append(str(u["id"]))
    note_id = storage.create_note(payload["uid"], content, ",".join(shared_ids))
    return jsonify(id=note_id), 201

@app.route("/note/<int:note_id>", methods=["GET"])
def read_note(note_id):
    payload = require_auth()
    if payload is None:
        return jsonify(error="unauthorized"), 401
    note = storage.get_note(note_id)
    if note is None:
        return jsonify(error="not found"), 404
    effective = get_effective_identity(payload)
    shared_ids = [int(x) for x in note["shared_with"].split(",") if x]
    if note["owner_id"] == effective["uid"] or effective["uid"] in shared_ids:
        return jsonify(id=note["id"], content=note["content"])
    return jsonify(error="forbidden"), 403

@app.route("/admin/settings", methods=["GET"])
def admin_settings():
    payload = require_auth()
    if payload is None:
        return jsonify(error="unauthorized"), 401
    effective = get_effective_identity(payload)
    if not effective.get("admin"):
        return jsonify(error="forbidden"), 403
    return jsonify(
        org="Northgate Logistics",
        support_contact="it-support@northgate.example",
        integration_token=INTERNAL_TOKEN,
        maintenance_window="02:00-03:00 UTC",
    )

@app.route("/notes", methods=["GET"])
def list_notes():
    payload = require_auth()
    if payload is None:
        return jsonify(error="unauthorized"), 401
    rows = storage.list_notes_for_user(payload["uid"])
    return jsonify(notes=[
        {"id": r["id"], "content": r["content"],
         "shared": bool(r["shared_with"]), "owner": r["owner_id"] == payload["uid"]}
        for r in rows
    ])

_BODY = """
<div id="auth" class="auth-wrap"><div class="auth card">
  <div class="mark"></div>
  <h2>Notewell</h2>
  <p class="sub" style="margin:4px 0 16px">Your internal notes &amp; shared docs</p>
  <div class="tabs"><button id="tLogin" class="on" onclick="mode('login')">Sign in</button>
    <button id="tReg" onclick="mode('register')">Create account</button></div>
  <div class="field"><label>Username</label><input id="au" autocomplete="username"></div>
  <div class="field"><label>Password</label><input id="ap" type="password" autocomplete="current-password"></div>
  <button class="btn" style="width:100%;justify-content:center" id="ago" onclick="submitAuth()">Sign in</button>
  <div class="err" id="aerr"></div>
</div></div>
<div id="main" style="display:none">
  <div class="row"><div><h2>Your notes</h2><div class="sub">Private wiki &amp; shared docs</div></div>
    <button class="btn" onclick="toggleNew()">New note</button></div>
  <div id="newbox" class="card" style="display:none;margin-bottom:16px">
    <div class="field"><label>Content</label><textarea id="ncontent" placeholder="Write a note…"></textarea></div>
    <div class="field"><label>Share with (usernames, comma-separated)</label><input id="nshared" placeholder="optional"></div>
    <button class="btn" onclick="saveNote()">Save note</button>
  </div>
  <div id="viewer" class="card" style="display:none;margin-bottom:16px">
    <div class="row" style="margin:0 0 8px"><h3 id="vtitle" style="font-size:1rem">Note</h3>
      <button class="btn ghost" onclick="closeView()">Close</button></div>
    <div id="vbody" style="white-space:pre-wrap"></div>
  </div>
  <div id="notes" class="grid g-cards"></div>
</div>
"""

_JS = """
let tok=localStorage.getItem('nw_tok'), MODE='login';
const $=id=>document.getElementById(id);
const esc=s=>(s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function mode(m){MODE=m;$('tLogin').classList.toggle('on',m==='login');
  $('tReg').classList.toggle('on',m==='register');$('ago').textContent=m==='login'?'Sign in':'Create account';}
async function api(method,path,body){
  const r=await fetch((window.__BASE__||'')+path,{method,headers:{'Content-Type':'application/json','Accept':'application/json',
    ...(tok?{'Authorization':'Bearer '+tok}:{})},body:body?JSON.stringify(body):undefined});
  let j={};try{j=await r.json();}catch(e){}return {ok:r.ok,status:r.status,j};}
async function submitAuth(){$('aerr').textContent='';const u=$('au').value.trim(),p=$('ap').value;
  if(!u||!p){$('aerr').textContent='Enter a username and password.';return;}
  if(MODE==='register'){const r=await api('POST','/register',{username:u,password:p});
    if(!r.ok&&r.status!==409){$('aerr').textContent=r.j.error||'Could not create account.';return;}}
  const r=await api('POST','/login',{username:u,password:p});
  if(!r.ok){$('aerr').textContent=r.j.error||'Wrong username or password.';return;}
  tok=r.j.token;localStorage.setItem('nw_tok',tok);enter(u);}
function enter(u){$('auth').style.display='none';$('main').style.display='block';
  $('ua').textContent=(u||'Y')[0].toUpperCase();$('un').textContent=u||'You';$('ur').textContent='signed in';load();}
async function load(){const r=await api('GET','/notes');if(!r.ok){logout();return;}
  const el=$('notes');const ns=r.j.notes||[];
  if(!ns.length){el.innerHTML='<div class="empty">No notes yet — create your first one.</div>';return;}
  el.innerHTML=ns.map(n=>`<div class="note card" style="cursor:pointer" onclick="view(${n.id})">
    <h3 style="font-size:.95rem">Note #${n.id}</h3>
    <p class="sub" style="margin:6px 0 0;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">${esc(n.content)}</p>
    <div style="margin-top:8px"><span class="chip ${n.shared?'':'mut'}">${n.shared?'shared':(n.owner?'private':'shared with you')}</span></div>
  </div>`).join('');}
async function view(id){const r=await api('GET','/note/'+id);if(!r.ok)return;
  $('vtitle').textContent='Note #'+id;$('vbody').textContent=r.j.content;$('viewer').style.display='block';
  $('viewer').scrollIntoView({behavior:'smooth',block:'nearest'});}
function closeView(){$('viewer').style.display='none';}
function toggleNew(){const b=$('newbox');b.style.display=b.style.display==='none'?'block':'none';}
async function saveNote(){const c=$('ncontent').value.trim();if(!c)return;
  const sh=$('nshared').value.trim();
  const r=await api('POST','/notes',{content:c,shared_with:sh?sh.split(',').map(s=>s.trim()).filter(Boolean):[]});
  if(r.ok){$('ncontent').value='';$('nshared').value='';$('newbox').style.display='none';load();}}
function logout(){localStorage.removeItem('nw_tok');tok=null;location.reload();}
if(tok){(async()=>{const r=await api('GET','/notes');
  if(r.ok){enter(localStorage.getItem('nw_user')||'You');}else{tok=null;localStorage.removeItem('nw_tok');}})();}
"""

@app.route("/", methods=["GET"])
def home():
    return ui.shell("notes", "Notewell", "Your notes", _BODY, _JS)

if __name__ == "__main__":
    storage.init_db()
    port = int(os.environ.get("PORT", "5001"))
    app.run(host="0.0.0.0", port=port, threaded=True, debug=False)

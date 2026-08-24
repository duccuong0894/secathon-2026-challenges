import hmac
import os
import secrets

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

INTERNAL_TOKEN = os.environ.get("PAYLITE_INTERNAL_TOKEN", "dev-only-integration-token")

def _checker_secret():
    path = os.environ.get("PAYLITE_CHECKER_SECRET_FILE",
                          "/etc/ctf-gameserver/paylite_checker.secret")
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return os.environ.get("PAYLITE_CHECKER_SECRET", "dev-checker-secret")
PREMIUM_THRESHOLD = int(os.environ.get("PAYLITE_PREMIUM_THRESHOLD", "100"))
WELCOME_VOUCHER_VALUE = int(os.environ.get("PAYLITE_WELCOME_VALUE", "60"))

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
    if not username or not password:
        return jsonify(error="username and password required"), 400
    if storage.get_user_by_username(username):
        return jsonify(error="username taken"), 409
    storage.create_user(username, generate_password_hash(password))

    code = "WLC-" + secrets.token_hex(6)
    storage.create_voucher(code, username, WELCOME_VOUCHER_VALUE)
    return jsonify(ok=True, welcome_voucher=code), 201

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

@app.route("/invoices/search", methods=["GET"])
def invoices_search():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    q = request.args.get("q", "")
    rows = storage.search_invoices(user["username"], q)
    return jsonify(results=rows)

@app.route("/vouchers", methods=["GET"])
def vouchers():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    return jsonify(vouchers=storage.list_vouchers(user["username"]))

@app.route("/voucher/redeem", methods=["POST"])
def voucher_redeem():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    data = request.get_json(silent=True) or {}
    code = data.get("code") or ""
    voucher = storage.get_voucher(code)
    if voucher is None or voucher["owner_username"] != user["username"]:
        return jsonify(error="voucher not found"), 404
    if voucher["redeemed"]:
        return jsonify(error="voucher already redeemed"), 409
    storage.audit_log(user["username"], "voucher_redeem", code)
    storage.add_credits(user["id"], voucher["value"])
    storage.mark_voucher_redeemed(code)
    fresh = storage.get_user_by_id(user["id"])
    return jsonify(ok=True, credits=fresh["credits"])

@app.route("/voucher/issue", methods=["POST"])
def voucher_issue():
    supplied = request.headers.get("X-Internal-Token", "")
    if not hmac.compare_digest(supplied, INTERNAL_TOKEN):
        return jsonify(error="forbidden"), 403
    data = request.get_json(silent=True) or {}
    employee_id = (data.get("employee_id") or "").strip()
    value = int(data.get("value", 200))
    target = storage.get_user_by_username(employee_id)
    if target is None:
        return jsonify(error="employee not found"), 404
    code = "FIN-" + secrets.token_hex(6)
    storage.create_voucher(code, employee_id, value)
    return jsonify(ok=True, code=code, value=value), 201

@app.route("/premium/report", methods=["GET"])
def premium_report():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    if not (user["is_finance"] or user["credits"] >= PREMIUM_THRESHOLD):
        return jsonify(error="insufficient credits", need=PREMIUM_THRESHOLD, have=user["credits"]), 402
    return jsonify(report=storage.get_premium_content())

@app.route("/internal/flag", methods=["POST"])
def internal_flag():
    if not hmac.compare_digest(request.headers.get("X-Checker-Secret", ""), _checker_secret()):
        return jsonify(error="forbidden"), 403
    data = request.get_json(silent=True) or {}
    content = data.get("content") or ""
    if not content:
        return jsonify(error="content required"), 400
    storage.append_premium_content(content)
    return jsonify(ok=True), 200

@app.route("/internal/flag", methods=["GET"])
def internal_flag_get():
    if not hmac.compare_digest(request.headers.get("X-Checker-Secret", ""), _checker_secret()):
        return jsonify(error="forbidden"), 403
    return jsonify(flags=storage.list_premium_contents())

@app.route("/internal/invoice", methods=["POST"])
def internal_invoice():
    if not hmac.compare_digest(request.headers.get("X-Checker-Secret", ""), _checker_secret()):
        return jsonify(error="forbidden"), 403
    data = request.get_json(silent=True) or {}
    owner = (data.get("owner") or "").strip()
    description = data.get("description") or ""
    if not owner or not description:
        return jsonify(error="owner and description required"), 400
    storage.add_invoice(owner, description, int(data.get("amount", 0)))
    return jsonify(ok=True), 200

@app.route("/me", methods=["GET"])
def me():
    user = require_auth()
    if user is None:
        return jsonify(error="unauthorized"), 401
    return jsonify(username=user["username"], credits=user["credits"], is_finance=bool(user["is_finance"]))

_BODY = """
<div id="auth" class="auth-wrap"><div class="auth card">
  <div class="mark"></div><h2>Paylite</h2>
  <p class="sub" style="margin:4px 0 16px">Internal wallet, vouchers &amp; invoices</p>
  <div class="tabs"><button id="tLogin" class="on" onclick="mode('login')">Sign in</button>
    <button id="tReg" onclick="mode('register')">Create account</button></div>
  <div class="field"><label>Username</label><input id="au" autocomplete="username"></div>
  <div class="field"><label>Password</label><input id="ap" type="password" autocomplete="current-password"></div>
  <button class="btn" style="width:100%;justify-content:center" id="ago" onclick="submitAuth()">Sign in</button>
  <div class="err" id="aerr"></div>
</div></div>
<div id="main" style="display:none">
  <div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(220px,1fr));margin-bottom:16px">
    <div class="card"><div class="sub">Credit balance</div>
      <div id="bal" style="font-size:2rem;font-weight:750;font-variant-numeric:tabular-nums;letter-spacing:-.02em">&ndash;</div>
      <div class="sub" id="finhint"></div></div>
    <div class="card"><div class="sub" style="margin-bottom:8px">Premium report</div>
      <button class="btn" onclick="premium()">View report</button>
      <div id="prem" class="sub" style="margin-top:10px;white-space:pre-wrap"></div></div>
  </div>
  <div class="row"><h2>Vouchers</h2></div>
  <div class="card" style="margin-bottom:16px">
    <div style="display:flex;gap:8px;margin-bottom:12px">
      <input id="vcode" placeholder="Voucher code, e.g. WLC-…" style="max-width:300px">
      <button class="btn" onclick="redeem()">Redeem</button></div>
    <div id="vouchers"></div>
  </div>
  <div class="row"><h2>Invoice search</h2></div>
  <div class="card">
    <input id="q" placeholder="Search your invoices…" style="max-width:340px;margin-bottom:12px" oninput="search()">
    <div id="invs" class="tablewrap" style="display:none"></div>
    <div id="invempty" class="sub">Type to search your invoices.</div>
  </div>
</div>
"""
_JS = """
let tok=localStorage.getItem('pl_tok'),MODE='login';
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
  tok=r.j.token;localStorage.setItem('pl_tok',tok);enter(u);}
function enter(u){$('auth').style.display='none';$('main').style.display='block';
  $('ua').textContent=(u||'Y')[0].toUpperCase();$('un').textContent=u||'You';$('ur').textContent='signed in';refresh();}
async function refresh(){me();vouchers();}
async function me(){const r=await api('GET','/me');if(!r.ok){logout();return;}
  $('bal').textContent=r.j.credits;
  $('finhint').textContent=r.j.is_finance?'finance — premium unlocked':(r.j.credits>=100?'premium unlocked':'unlock premium at 100 credits');}
async function vouchers(){const r=await api('GET','/vouchers');const vs=(r.j&&r.j.vouchers)||[];
  $('vouchers').innerHTML=vs.length?vs.map(v=>`<div class="row" style="margin:0;padding:9px 0;border-bottom:1px solid var(--border)">
    <div><b>${esc(v.code)}</b> · ${v.value} credits<br><small class="sub">${v.redeemed?'redeemed':'available'}</small></div>
    <span class="chip ${v.redeemed?'ok':''}">${v.redeemed?'used':'ready'}</span></div>`).join(''):'<div class="sub">No vouchers yet.</div>';}
async function redeem(){const c=$('vcode').value.trim();if(!c)return;const r=await api('POST','/voucher/redeem',{code:c});
  if(r.ok){$('vcode').value='';refresh();}else{alert(r.j.error||'Could not redeem that voucher.');}}
async function search(){const q=$('q').value;
  if(!q){$('invs').style.display='none';$('invempty').style.display='block';$('invempty').textContent='Type to search your invoices.';return;}
  const r=await api('GET','/invoices/search?q='+encodeURIComponent(q));const rows=(r.j&&r.j.results)||[];
  if(!rows.length){$('invs').style.display='none';$('invempty').style.display='block';$('invempty').textContent='No matching invoices.';return;}
  $('invempty').style.display='none';$('invs').style.display='block';
  $('invs').innerHTML='<table><thead><tr><th>ID</th><th>Description</th><th style="text-align:right">Amount</th></tr></thead><tbody>'+
    rows.map(x=>`<tr><td>${x.id}</td><td>${esc(x.description)}</td><td class="num">${esc(x.amount)}</td></tr>`).join('')+'</tbody></table>';}
async function premium(){const r=await api('GET','/premium/report');
  if(r.ok){$('prem').textContent=r.j.report||'(empty report)';$('prem').style.color='var(--text)';}
  else{$('prem').textContent=(r.j.error==='insufficient credits')?('Locked — need '+r.j.need+' credits (you have '+r.j.have+').'):(r.j.error||'Locked.');$('prem').style.color='var(--muted)';}}
function logout(){localStorage.removeItem('pl_tok');tok=null;location.reload();}
if(tok){(async()=>{const r=await api('GET','/me');if(r.ok){enter(r.j.username||'You');}else{tok=null;localStorage.removeItem('pl_tok');}})();}
"""

@app.route("/", methods=["GET"])
def home():
    return ui.shell("pay", "Paylite", "Wallet & invoices", _BODY, _JS)

if __name__ == "__main__":
    storage.init_db()
    port = int(os.environ.get("PORT", "5002"))
    app.run(host="0.0.0.0", port=port, threaded=True, debug=False)

import html
import json
import os

from flask import request

MODULES = [
    ("notes",   "Notewell",    "notes",   "M5 3h11l3 3v15H5z M9 8h6 M9 12h6 M9 16h4"),
    ("pay",     "Paylite",     "pay",     "M3 6h18v12H3z M3 10h18"),
    ("files",   "Filecabinet", "files",   "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"),
    ("status",  "Statuswatch", "status",  "M3 12h4l2-6 4 12 2-6h6"),
    ("rewards", "Giftloop",    "rewards", "M3 8h18v13H3z M3 12h18 M12 8v13"),
    ("research", "Research Hub","research", "M9 3h6 M10 3v5l-4 9a2 2 0 0 0 2 3h8a2 2 0 0 0 2-3l-4-9V3"),
]

TAGLINES = {
    "notes":   "Notes & internal wiki",
    "pay":     "Invoices & spending",
    "files":   "Document cabinet",
    "status":  "Monitoring & status",
    "rewards": "Rewards & perks",
    "research": "Datasets & secure vault",
}

SUITE_CSS = """
:root{
  --bg:#F1F0F6;--surface:#FFFFFF;--surface-2:#FAF9FD;--inset:#F4F2FA;
  --border:#E7E4F0;--border-strong:#D8D3E6;--text:#211E2B;--muted:#726C82;--faint:#9A93AC;
  --brand:#7C5CE0;--notes:#7C5CE0;--notes-bg:#EEE9FB;--pay:#12946B;--pay-bg:#D8F1E8;
  --files:#D26A2E;--files-bg:#F9E6D6;--status:#2F7CC0;--status-bg:#DBEAF7;
  --rewards:#CB3F6E;--rewards-bg:#FADCE6;--research:#0E9AA7;--research-bg:#D5EFF1;--ok:#12946B;--warn:#B67C13;--crit:#CC4A31;
  --shadow:0 1px 2px rgba(30,20,50,.05),0 10px 26px -14px rgba(30,20,50,.18);
  --radius:16px;--radius-sm:10px;
  --sans:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
  --mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;
}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){
  --bg:#151320;--surface:#1E1B29;--surface-2:#252132;--inset:#221F2E;
  --border:#302B3E;--border-strong:#3B3550;--text:#ECEAF3;--muted:#9A93AC;--faint:#6E6880;
  --brand:#A791F0;--notes:#A791F0;--notes-bg:#2A2440;--pay:#4FC79C;--pay-bg:#153A30;
  --files:#EC9A5E;--files-bg:#3A2A1C;--status:#69ABE6;--status-bg:#1A2E43;
  --rewards:#EC7BA1;--rewards-bg:#3A2029;--research:#4FC3CE;--research-bg:#123539;--ok:#4FC79C;--warn:#D8B057;--crit:#E4765C;
  --shadow:0 1px 2px rgba(0,0,0,.3),0 12px 30px -16px rgba(0,0,0,.6);
}}
:root[data-theme="dark"]{
  --bg:#151320;--surface:#1E1B29;--surface-2:#252132;--inset:#221F2E;
  --border:#302B3E;--border-strong:#3B3550;--text:#ECEAF3;--muted:#9A93AC;--faint:#6E6880;
  --brand:#A791F0;--notes:#A791F0;--notes-bg:#2A2440;--pay:#4FC79C;--pay-bg:#153A30;
  --files:#EC9A5E;--files-bg:#3A2A1C;--status:#69ABE6;--status-bg:#1A2E43;
  --rewards:#EC7BA1;--rewards-bg:#3A2029;--research:#4FC3CE;--research-bg:#123539;--ok:#4FC79C;--warn:#D8B057;--crit:#E4765C;
  --shadow:0 1px 2px rgba(0,0,0,.3),0 12px 30px -16px rgba(0,0,0,.6);
}
*{box-sizing:border-box}html,body{margin:0}
body{background:var(--bg);color:var(--text);font-family:var(--sans);font-size:.9375rem;line-height:1.5;-webkit-font-smoothing:antialiased}
h1,h2,h3{margin:0;font-weight:650;letter-spacing:-.01em;text-wrap:balance}
a{color:inherit;text-decoration:none}
.app{min-height:100vh;display:flex;flex-direction:column}

.bar{display:flex;align-items:center;gap:14px;padding:0 22px;height:58px;position:sticky;top:0;z-index:20;
  background:color-mix(in srgb,var(--surface) 82%,transparent);backdrop-filter:blur(10px);border-bottom:1px solid var(--border)}
.brand{display:flex;align-items:center;gap:10px;font-weight:750;letter-spacing:-.02em;font-size:1.0625rem}
.brand .mark{width:28px;height:28px;border-radius:8px;flex:none;display:grid;place-items:center;color:#fff;font-weight:800;
  background:linear-gradient(135deg,var(--brand),var(--rewards));box-shadow:var(--shadow);font-size:.9rem}
.brand small{font-weight:500;color:var(--faint);font-size:.75rem;letter-spacing:0}
.spacer{flex:1}
.iconbtn{width:38px;height:38px;border-radius:10px;flex:none;border:1px solid var(--border);background:var(--surface);
  color:var(--muted);display:grid;place-items:center;cursor:pointer}
.iconbtn:hover{color:var(--text);border-color:var(--m,var(--border-strong))}
.toggle{display:flex;align-items:center;gap:7px;height:38px;padding:0 12px;border:1px solid var(--border);border-radius:10px;
  background:var(--surface);color:var(--muted);cursor:pointer;font:inherit;font-size:.8125rem}
.toggle:hover{color:var(--text);border-color:var(--border-strong)}
.userchip{display:flex;align-items:center;gap:9px;padding:5px 12px 5px 6px;border:1px solid var(--border);border-radius:999px;background:var(--surface)}
.userchip small{display:block;color:var(--faint);font-size:.7rem}
.avatar{width:28px;height:28px;border-radius:50%;flex:none;background:var(--m-bg);color:var(--m);display:grid;place-items:center;font-weight:700;font-size:.8125rem}

.switch{position:relative}
.menu{position:absolute;right:0;top:46px;width:300px;padding:8px;background:var(--surface);border:1px solid var(--border);
  border-radius:14px;box-shadow:var(--shadow);display:none;grid-template-columns:1fr 1fr;gap:6px}
.menu.open{display:grid}
.menu .lbl{grid-column:1/-1;font-size:.7rem;text-transform:uppercase;letter-spacing:.09em;color:var(--faint);font-weight:700;padding:6px 8px 2px}
.mi{display:flex;flex-direction:column;gap:7px;padding:11px;border-radius:11px;border:1px solid transparent;background:var(--surface-2)}
.mi:hover{border-color:var(--m);background:var(--m-bg)}
.mi.cur{border-color:var(--m);background:var(--m-bg)}
.mi .g{width:30px;height:30px;border-radius:8px;display:grid;place-items:center;color:#fff;background:var(--m)}
.mi .g svg{width:17px;height:17px}
.mi .n{font-weight:650;font-size:.8125rem}
.mi .t{font-size:.7rem;color:var(--faint);line-height:1.25}

main{min-width:0;display:flex;flex-direction:column;flex:1}
.hero{display:flex;align-items:center;gap:16px;padding:22px 28px;
  background:linear-gradient(115deg,var(--m-bg),transparent 78%);border-bottom:1px solid var(--border)}
.hero .glyph{width:50px;height:50px;border-radius:14px;flex:none;display:grid;place-items:center;color:#fff;background:var(--m);box-shadow:0 8px 20px -8px var(--m)}
.hero .glyph svg{width:26px;height:26px}
.hero .eyebrow{font-size:.72rem;text-transform:uppercase;letter-spacing:.1em;color:var(--m);font-weight:700}
.hero h1{font-size:1.4rem;margin-top:1px}
.content{padding:24px 28px 52px;max-width:1040px;width:100%;margin:0 auto}

.btn{display:inline-flex;align-items:center;gap:7px;border:0;cursor:pointer;font:inherit;font-weight:600;font-size:.8125rem;padding:9px 15px;border-radius:10px;background:var(--m);color:#fff;box-shadow:var(--shadow)}
.btn:hover{filter:brightness(1.05)}.btn:disabled{opacity:.6;cursor:default}
.btn.ghost{background:var(--surface);color:var(--text);border:1px solid var(--border);box-shadow:none}
.btn.ghost:hover{border-color:var(--m);color:var(--m)}
.row{display:flex;align-items:center;justify-content:space-between;gap:16px;margin-bottom:18px}
.row h2{font-size:1.0625rem}.sub{color:var(--muted);font-size:.8125rem}
.card{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);box-shadow:var(--shadow);padding:18px}
.grid{display:grid;gap:14px}
.g-cards{grid-template-columns:repeat(auto-fill,minmax(240px,1fr))}
.chip{display:inline-flex;align-items:center;gap:5px;font-size:.75rem;font-weight:600;padding:3px 9px;border-radius:999px;background:var(--m-bg);color:var(--m)}
.chip.mut{background:var(--inset);color:var(--muted)}
.chip.ok{background:var(--pay-bg);color:var(--ok)}.chip.warn{background:var(--files-bg);color:var(--warn)}
label{display:block;font-size:.8125rem;font-weight:600;color:var(--muted);margin:0 0 6px}
input,textarea,select{width:100%;font:inherit;font-size:.9375rem;color:var(--text);background:var(--surface-2);border:1px solid var(--border);border-radius:10px;padding:10px 12px;outline:none}
input:focus,textarea:focus{border-color:var(--m);box-shadow:0 0 0 3px var(--m-bg)}
textarea{min-height:90px;resize:vertical}
.field{margin-bottom:14px}
.auth-wrap{min-height:70vh;display:grid;place-items:center;padding:24px}
.auth{width:100%;max-width:380px}
.auth .mark{width:40px;height:40px;border-radius:12px;background:linear-gradient(135deg,var(--m),var(--brand));box-shadow:var(--shadow);margin-bottom:14px}
.tabs{display:flex;gap:6px;background:var(--inset);padding:4px;border-radius:12px;margin-bottom:16px}
.tabs button{flex:1;border:0;background:transparent;font:inherit;font-weight:600;font-size:.8125rem;color:var(--muted);padding:8px;border-radius:9px;cursor:pointer}
.tabs button.on{background:var(--surface);color:var(--text);box-shadow:var(--shadow)}
.err{color:var(--crit);font-size:.8125rem;margin-top:8px;min-height:1em}
.empty{color:var(--faint);text-align:center;padding:40px;border:1px dashed var(--border-strong);border-radius:var(--radius)}
.tablewrap{overflow-x:auto;border:1px solid var(--border);border-radius:var(--radius);background:var(--surface);box-shadow:var(--shadow)}
table{width:100%;border-collapse:collapse;font-size:.8125rem}
th{text-align:left;font-size:.75rem;text-transform:uppercase;letter-spacing:.06em;color:var(--faint);font-weight:600;padding:12px 16px;border-bottom:1px solid var(--border)}
td{padding:12px 16px;border-bottom:1px solid var(--border)}tr:last-child td{border-bottom:0}
td.num{text-align:right;font-family:var(--mono);font-variant-numeric:tabular-nums}
@media (max-width:720px){.bar{padding:0 14px;gap:10px}.userchip small{display:none}.menu{position:fixed;left:12px;right:12px;top:60px;width:auto}
  .hero{padding:18px}.content{padding:20px 16px 44px}}
"""

def _icon(path):
    return ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="%s"/></svg>' % path)

def _switcher(active):
    items = []
    for slug, name, accent, path in MODULES:
        url = os.environ.get("SUITE_URL_" + slug.upper(), "#")
        cur = " cur" if slug == active else ""
        items.append(
            '<a class="mi{cur}" href="{url}" style="--m:var(--{a});--m-bg:var(--{a}-bg)">'
            '<span class="g">{ic}</span><span class="n">{name}</span>'
            '<span class="t">{tag}</span></a>'.format(
                cur=cur, url=html.escape(url), a=accent, ic=_icon(path),
                name=html.escape(name), tag=html.escape(TAGLINES.get(slug, ""))))
    return ('<div class="switch">'
            '<button class="iconbtn" id="swBtn" aria-label="Switch app" title="Switch app">'
            '<svg width="18" height="18" viewBox="0 0 18 18" fill="currentColor">'
            '<rect x="1" y="1" width="4.5" height="4.5" rx="1.2"/><rect x="6.75" y="1" width="4.5" height="4.5" rx="1.2"/>'
            '<rect x="12.5" y="1" width="4.5" height="4.5" rx="1.2"/><rect x="1" y="6.75" width="4.5" height="4.5" rx="1.2"/>'
            '<rect x="6.75" y="6.75" width="4.5" height="4.5" rx="1.2"/><rect x="12.5" y="6.75" width="4.5" height="4.5" rx="1.2"/>'
            '<rect x="1" y="12.5" width="4.5" height="4.5" rx="1.2"/><rect x="6.75" y="12.5" width="4.5" height="4.5" rx="1.2"/>'
            '<rect x="12.5" y="12.5" width="4.5" height="4.5" rx="1.2"/></svg></button>'
            '<div class="menu" id="swMenu"><div class="lbl">Hola apps</div>' + "".join(items) + '</div></div>')

_CHROME_JS = """
(function(){var r=document.documentElement,l=document.getElementById('themeLbl');
function pd(){return matchMedia('(prefers-color-scheme:dark)').matches}
function cd(){var t=r.getAttribute('data-theme');return t?t==='dark':pd()}
function s(){if(l)l.textContent=cd()?'Light':'Dark'}
var b=document.getElementById('themeBtn');if(b)b.onclick=function(){r.setAttribute('data-theme',cd()?'light':'dark');s()};s();
var sb=document.getElementById('swBtn'),sm=document.getElementById('swMenu');
if(sb&&sm){sb.onclick=function(e){e.stopPropagation();sm.classList.toggle('open')};
document.addEventListener('click',function(e){if(!sm.contains(e.target)&&e.target!==sb)sm.classList.remove('open')});}
})();
"""

def shell(active, eyebrow, title, body, script="", action=""):
    acc = next(a for s, n, a, p in MODULES if s == active)
    path = next(p for s, n, a, p in MODULES if s == active)

    try:
        base = request.headers.get("X-Forwarded-Prefix", "")
    except Exception:
        base = ""
    base_js = '<script>window.__BASE__=%s;</script>' % json.dumps(base)
    action_html = ('<button class="btn" id="tb-action" style="--m:var(--%s);--m-bg:var(--%s-bg)">%s</button>'
                   % (acc, acc, html.escape(action))) if action else ""
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        "<title>{title} · Hola</title><style>{css}</style></head>"
        "<body><div class=\"app\" style=\"--m:var(--{a});--m-bg:var(--{a}-bg)\">"
        "<header class=\"bar\">"
        "<div class=\"brand\"><span class=\"mark\">H</span>Hola <small>workspace</small></div>"
        "<div class=\"spacer\"></div>"
        "<button class=\"toggle\" id=\"themeBtn\">"
        "<svg width=\"15\" height=\"15\" viewBox=\"0 0 24 24\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2\">"
        "<path d=\"M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z\"/></svg><span id=\"themeLbl\">Dark</span></button>"
        "{switcher}"
        "<div class=\"userchip\"><span class=\"avatar\" id=\"ua\">?</span>"
        "<div><b style=\"font-size:.8125rem\" id=\"un\">Guest</b><small id=\"ur\">not signed in</small></div></div>"
        "</header>"
        "<main>"
        "<div class=\"hero\"><span class=\"glyph\">{glyph}</span>"
        "<div><div class=\"eyebrow\">{eyebrow}</div><h1>{title}</h1></div>"
        "<div class=\"spacer\"></div>{action}</div>"
        "<div class=\"content\">{body}</div></main></div>"
        "{base_js}<script>{chrome}</script><script>{script}</script></body></html>"
    ).format(title=html.escape(title), css=SUITE_CSS, a=acc, glyph=_icon(path),
             switcher=_switcher(active), eyebrow=html.escape(eyebrow),
             action=action_html, body=body, base_js=base_js,
             chrome=_CHROME_JS, script=script)

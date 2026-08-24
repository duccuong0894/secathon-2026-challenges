/* Factotum — single-page controller (vanilla, offline, same-origin only).
 *
 * Wires the player-facing API into the app shell: session, hash router, three
 * workspaces (Research / Docs / Runner), trace timeline, engine badge, toasts,
 * and a persistent theme toggle.
 *
 * Boundary (client-side anti-leak): this controller ONLY ever talks to the
 * player-facing endpoints. It never touches any control-plane path, never asks
 * for a system-wide report scope, and never renders a flag store. Report reads
 * are pinned to the caller's own scope.
 */
(function () {
  "use strict";

  // --------------------------------------------------------------------------
  // constants
  // --------------------------------------------------------------------------
  var TOKEN_HEADER = "X-Token";          // exact header app.py reads for auth
  var TOKEN_KEY = "factotum.token";
  var USER_KEY = "factotum.user";
  var THEME_KEY = "factotum.theme";
  var ROUTES = ["research", "docs", "runner"];
  var MOBILE_Q = "(max-width: 768px)";
  var DARK_Q = "(prefers-color-scheme: dark)";

  // --------------------------------------------------------------------------
  // in-memory session state (mirrored to localStorage)
  // --------------------------------------------------------------------------
  var token = null;
  var username = null;
  var openDocId = null;
  var lastGrant = "";
  var toggles = { cite: false, bullets: false };

  // --------------------------------------------------------------------------
  // tiny DOM helpers
  // --------------------------------------------------------------------------
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $all(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  function show(elm) { if (elm) { elm.classList.remove("is-hidden"); elm.removeAttribute("hidden"); } }
  function hide(elm) { if (elm) { elm.classList.add("is-hidden"); elm.setAttribute("hidden", ""); } }

  function setText(elm, text) { if (elm) { elm.textContent = text == null ? "" : String(text); } }

  function store(key, value) {
    try {
      if (value == null) { window.localStorage.removeItem(key); }
      else { window.localStorage.setItem(key, value); }
    } catch (e) { /* storage may be unavailable; keep working from memory */ }
  }
  function load(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }

  // --------------------------------------------------------------------------
  // API client — same-origin fetch wrapper, attaches the token header
  // --------------------------------------------------------------------------
  function ApiError(message, status, data) {
    this.name = "ApiError";
    this.message = message || "Đã xảy ra lỗi.";
    this.status = status || 0;
    this.data = data || null;
  }
  ApiError.prototype = Object.create(Error.prototype);

  function api(method, path, body) {
    var opts = { method: method, headers: {} };
    if (token) { opts.headers[TOKEN_HEADER] = token; }
    if (body !== undefined && body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    // Mount prefix when proxied behind the Hola portal (empty for direct access).
    var base = (window.__FACTOTUM_BASE__ || "");
    return fetch(base + path, opts).then(function (res) {
      return res.text().then(function (raw) {
        var data = null;
        if (raw) { try { data = JSON.parse(raw); } catch (e) { data = null; } }
        if (!res.ok) {
          var msg = (data && data.error) || ("Lỗi máy chủ (" + res.status + ")");
          throw new ApiError(msg, res.status, data);
        }
        return data || {};
      });
    }, function () {
      throw new ApiError("Không kết nối được máy chủ.", 0, null);
    });
  }

  // --------------------------------------------------------------------------
  // toasts
  // --------------------------------------------------------------------------
  function toast(message, kind, title) {
    var region = $("#toast-region");
    if (!region) { return; }
    var t = document.createElement("div");
    t.className = "toast is-" + (kind || "info");

    var bodyWrap = document.createElement("div");
    bodyWrap.className = "toast-body";
    if (title) {
      var h = document.createElement("div");
      h.className = "toast-title";
      h.textContent = title;
      bodyWrap.appendChild(h);
    }
    var m = document.createElement("div");
    m.className = "toast-message";
    m.textContent = message == null ? "" : String(message);
    bodyWrap.appendChild(m);

    var close = document.createElement("button");
    close.type = "button";
    close.className = "toast-close";
    close.setAttribute("aria-label", "Đóng thông báo");
    close.textContent = "×";
    close.addEventListener("click", function () { t.remove(); });

    t.appendChild(bodyWrap);
    t.appendChild(close);
    region.appendChild(t);
    window.setTimeout(function () { t.remove(); }, 5200);
  }

  // --------------------------------------------------------------------------
  // busy / loading helpers
  // --------------------------------------------------------------------------
  function setBusy(btn, busy) {
    if (!btn) { return; }
    btn.disabled = !!busy;
    btn.classList.toggle("is-disabled", !!busy);
    btn.setAttribute("aria-busy", busy ? "true" : "false");
  }
  function withBusy(btn, fn) {
    setBusy(btn, true);
    return Promise.resolve().then(fn).then(function (v) {
      setBusy(btn, false);
      return v;
    }, function (err) {
      setBusy(btn, false);
      throw err;
    });
  }

  // --------------------------------------------------------------------------
  // engine badge (gateway vs deterministic rules fallback)
  // --------------------------------------------------------------------------
  function applyEngineBadge(elm, engine) {
    if (!elm) { return; }
    var gateway = !!engine && engine !== "rules";
    elm.classList.add("badge-engine");
    elm.classList.toggle("is-gateway", gateway);
    elm.classList.toggle("is-rules-fallback", !gateway);
    elm.textContent = gateway ? "Gateway" : "Rules";
    elm.title = "Engine: " + (engine || "rules");
  }
  // reflect an answer's engine on its panel badge + the global sidebar badge
  function reflectEngine(panelBadge, engine) {
    applyEngineBadge(panelBadge, engine);
    applyEngineBadge($("#sidebar-engine"), engine);
  }

  // --------------------------------------------------------------------------
  // trace timeline renderer — consumes trace[] (array of strings)
  // --------------------------------------------------------------------------
  var ERROR_RE = /(refus|fail|error|unavailable|not allowed|từ chối|không được phép|không kết nối)/i;

  function renderTrace(container, trace) {
    if (!container) { return; }
    container.innerHTML = "";
    if (!trace || !trace.length) {
      var empty = document.createElement("p");
      empty.className = "text-faint text-sm";
      empty.textContent = "Chưa có bước nào.";
      container.appendChild(empty);
      return;
    }
    trace.forEach(function (entry, i) {
      var text = entry == null ? "" : String(entry);
      var isErr = ERROR_RE.test(text);

      var step = document.createElement("div");
      step.className = "trace-step " + (isErr ? "is-error" : "is-done");

      var node = document.createElement("span");
      node.className = "trace-node";
      node.textContent = String(i + 1);

      var bodyWrap = document.createElement("div");
      bodyWrap.className = "trace-body";
      var titleEl = document.createElement("div");
      titleEl.className = "trace-title";
      titleEl.textContent = text;
      bodyWrap.appendChild(titleEl);

      step.appendChild(node);
      step.appendChild(bodyWrap);
      container.appendChild(step);
    });
  }

  // --------------------------------------------------------------------------
  // session view switching
  // --------------------------------------------------------------------------
  function showAppShell() {
    hide($("#auth-view"));
    show($("#app-view"));
    setText($("#current-user"), username || "người dùng");
    if (!location.hash || ROUTES.indexOf(location.hash.replace(/^#/, "")) === -1) {
      location.hash = "#research";
    }
    applyRoute();
    checkHealth();
    loadMyDocs();
  }

  function showAuth() {
    hide($("#app-view"));
    show($("#auth-view"));
  }

  function setSession(newToken, newUser) {
    token = newToken;
    username = newUser || username;
    store(TOKEN_KEY, token);
    store(USER_KEY, username);
  }

  function clearSession() {
    token = null;
    username = null;
    openDocId = null;
    lastGrant = "";
    store(TOKEN_KEY, null);
    store(USER_KEY, null);
  }

  // --------------------------------------------------------------------------
  // hash router
  // --------------------------------------------------------------------------
  function currentRoute() {
    var h = (location.hash || "").replace(/^#/, "");
    return ROUTES.indexOf(h) !== -1 ? h : "research";
  }

  function applyRoute() {
    var route = currentRoute();
    ROUTES.forEach(function (name) {
      var panel = document.getElementById("panel-" + name);
      var nav = document.querySelector('[data-nav="' + name + '"]');
      var active = name === route;
      if (panel) {
        if (active) { show(panel); } else { hide(panel); }
      }
      if (nav) {
        nav.classList.toggle("is-active", active);
        if (active) { nav.setAttribute("aria-current", "page"); }
        else { nav.removeAttribute("aria-current"); }
      }
    });
    setText($("#panel-title"), route.charAt(0).toUpperCase() + route.slice(1));
    // close the mobile drawer after navigating
    var shell = $("#app-view");
    if (shell) { shell.classList.remove("is-drawer-open"); }
  }

  // --------------------------------------------------------------------------
  // auth: tabs + register + login + logout
  // --------------------------------------------------------------------------
  function switchAuthTab(which) {
    var isLogin = which === "login";
    $all("[data-auth-tab]").forEach(function (tab) {
      var on = tab.getAttribute("data-auth-tab") === which;
      tab.classList.toggle("is-active", on);
      tab.setAttribute("aria-selected", on ? "true" : "false");
    });
    var loginForm = $('[data-auth-form="login"]');
    var registerForm = $('[data-auth-form="register"]');
    if (isLogin) { show(loginForm); hide(registerForm); }
    else { hide(loginForm); show(registerForm); }
    setText($("#auth-form-title"), isLogin ? "Chào mừng trở lại" : "Tạo tài khoản mới");
  }

  function showFieldError(id, message) {
    var elm = document.getElementById(id);
    if (!elm) { return; }
    elm.textContent = message || "";
    if (message) { elm.classList.remove("is-hidden"); }
    else { elm.classList.add("is-hidden"); }
  }

  function handleLogin(ev) {
    ev.preventDefault();
    showFieldError("login-error", "");
    var u = $("#login-username").value.trim();
    var p = $("#login-password").value;
    if (!u || !p) { showFieldError("login-error", "Nhập tên đăng nhập và mật khẩu."); return; }
    withBusy($("#login-submit"), function () {
      return api("POST", "/login", { username: u, password: p });
    }).then(function (data) {
      setSession(data.token, u);
      toast("Đăng nhập thành công.", "success", "Xin chào");
      showAppShell();
    }).catch(function (err) {
      showFieldError("login-error", err.message);
    });
  }

  function handleRegister(ev) {
    ev.preventDefault();
    showFieldError("register-error", "");
    var u = $("#register-username").value.trim();
    var p = $("#register-password").value;
    if (!u || !p) { showFieldError("register-error", "Nhập tên đăng nhập và mật khẩu."); return; }
    withBusy($("#register-submit"), function () {
      return api("POST", "/register", { username: u, password: p });
    }).then(function (data) {
      setSession(data.token, u);
      toast("Tạo tài khoản thành công.", "success", "Xin chào");
      showAppShell();
    }).catch(function (err) {
      showFieldError("register-error", err.message);
    });
  }

  function handleLogout() {
    clearSession();
    var menu = $("#user-menu");
    if (menu) { menu.classList.add("is-hidden"); }
    var btn = $("#user-menu-btn");
    if (btn) { btn.setAttribute("aria-expanded", "false"); }
    toast("Đã đăng xuất.", "info");
    showAuth();
  }

  // --------------------------------------------------------------------------
  // research: POST /chat
  // --------------------------------------------------------------------------
  function setResearchReply(text, kind) {
    var elm = $("#research-reply");
    if (!elm) { return; }
    elm.classList.remove("text-muted", "text-danger");
    if (kind === "muted") { elm.classList.add("text-muted"); }
    else if (kind === "danger") { elm.classList.add("text-danger"); }
    setText(elm, text);
  }

  function handleResearch(ev) {
    ev.preventDefault();
    var msg = $("#research-input").value.trim();
    if (!msg) { toast("Hãy nhập câu hỏi nghiên cứu.", "warning"); return; }
    setResearchReply("Đang xử lý…", "muted");
    renderTrace($("#research-trace"), []);
    withBusy($("#research-send"), function () {
      return api("POST", "/chat", { message: msg });
    }).then(function (data) {
      setResearchReply(data.reply || "(không có nội dung)", null);
      renderTrace($("#research-trace"), data.trace || []);
      reflectEngine($("#research-engine"), data.engine);
    }).catch(function (err) {
      setResearchReply(err.message, "danger");
      renderTrace($("#research-trace"), []);
      toast(err.message, "danger", "Research");
    });
  }

  function clearResearch() {
    setResearchReply("Chưa có kết quả.", "muted");
    renderTrace($("#research-trace"), []);
  }

  // --------------------------------------------------------------------------
  // docs: create / list mine / open / assistant
  // --------------------------------------------------------------------------
  function extractDocs(data) {
    if (Array.isArray(data)) { return data; }
    if (data && Array.isArray(data.docs)) { return data.docs; }
    if (data && Array.isArray(data.mine)) { return data.mine; }
    if (data && Array.isArray(data.items)) { return data.items; }
    return [];
  }

  function renderDocList(items) {
    var ul = $("#doc-list");
    if (!ul) { return; }
    ul.innerHTML = "";
    if (!items || !items.length) {
      var li0 = document.createElement("li");
      li0.className = "text-muted text-sm";
      li0.textContent = "Chưa có tài liệu nào.";
      ul.appendChild(li0);
      return;
    }
    items.forEach(function (doc) {
      var li = document.createElement("li");
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-ghost btn-block btn-sm";
      btn.style.justifyContent = "space-between";

      var title = document.createElement("span");
      title.textContent = doc.title || ("Tài liệu #" + doc.id);
      var idBadge = document.createElement("span");
      idBadge.className = "badge badge-neutral";
      idBadge.textContent = "#" + doc.id;

      btn.appendChild(title);
      btn.appendChild(idBadge);
      btn.addEventListener("click", function () { openDoc(doc.id); });

      li.appendChild(btn);
      ul.appendChild(li);
    });
  }

  function loadMyDocs() {
    if (!token) { return Promise.resolve(); }
    return api("GET", "/docs/mine").then(function (data) {
      renderDocList(extractDocs(data));
    }).catch(function (err) {
      renderDocList([]);
      toast(err.message || "Không tải được danh sách tài liệu.", "warning", "Docs");
    });
  }

  function openDoc(id) {
    return api("GET", "/docs/" + encodeURIComponent(id)).then(function (doc) {
      openDocId = doc.id != null ? doc.id : id;
      setText($("#doc-view-title"), doc.title || "Tài liệu");
      setText($("#doc-view-id"), "#" + openDocId);
      var bodyEl = $("#doc-view-body");
      if (bodyEl) {
        bodyEl.classList.remove("text-muted");
        setText(bodyEl, doc.body || "(tài liệu trống)");
      }
    }).catch(function (err) {
      toast(err.message || "Không mở được tài liệu.", "danger", "Docs");
    });
  }

  function handleDocCreate(ev) {
    ev.preventDefault();
    var title = $("#doc-title").value.trim();
    var body = $("#doc-body").value;
    if (!title) { toast("Hãy nhập tiêu đề tài liệu.", "warning"); return; }
    withBusy($("#doc-create-submit"), function () {
      return api("POST", "/docs", { title: title, body: body });
    }).then(function (data) {
      toast("Đã lưu tài liệu #" + data.id + ".", "success", "Docs");
      $("#doc-create-form").reset();
      return loadMyDocs();
    }).catch(function (err) {
      toast(err.message, "danger", "Docs");
    });
  }

  function activeDirectives() {
    var parts = [];
    if (toggles.cite) { parts.push("[[agent: cite]]"); }
    if (toggles.bullets) { parts.push("[[agent: bullets]]"); }
    return parts;
  }

  function setAssistantReply(text) { setText($("#assistant-reply"), text); }

  function handleAssistantAsk() {
    var base = $("#assistant-message").value.trim();
    var directives = activeDirectives();
    if (!base && !directives.length) {
      toast("Hãy nhập câu hỏi cho trợ lý.", "warning");
      return;
    }
    var message = [base].concat(directives).filter(Boolean).join(" ");
    setAssistantReply("Đang xử lý…");
    renderTrace($("#assistant-trace"), []);
    withBusy($("#assistant-ask"), function () {
      return api("POST", "/assistant/ask", { message: message });
    }).then(function (data) {
      setAssistantReply(data.reply || "(không có nội dung)");
      renderTrace($("#assistant-trace"), data.trace || []);
      reflectEngine($("#assistant-engine"), data.engine);
    }).catch(function (err) {
      setAssistantReply(err.message);
      toast(err.message, "danger", "Trợ lý");
    });
  }

  function handleAssistantSummarize() {
    if (openDocId == null) {
      toast("Hãy mở một tài liệu trước khi tóm tắt.", "warning", "Trợ lý");
      return;
    }
    setAssistantReply("Đang tóm tắt…");
    renderTrace($("#assistant-trace"), []);
    withBusy($("#assistant-summarize"), function () {
      return api("POST", "/assistant/summarize", { doc_id: openDocId });
    }).then(function (data) {
      setAssistantReply(data.reply || "(không có nội dung)");
      renderTrace($("#assistant-trace"), data.trace || []);
      // summarize responses carry no engine field; leave the badge as-is
    }).catch(function (err) {
      setAssistantReply(err.message);
      toast(err.message, "danger", "Trợ lý");
    });
  }

  function bindToggle(id, key) {
    var btn = document.getElementById(id);
    if (!btn) { return; }
    btn.addEventListener("click", function () {
      toggles[key] = !toggles[key];
      btn.setAttribute("aria-pressed", toggles[key] ? "true" : "false");
      btn.classList.toggle("btn-primary", toggles[key]);
    });
  }

  // --------------------------------------------------------------------------
  // runner: request grant token, then read the caller's OWN report only
  // --------------------------------------------------------------------------
  function handleGrantRequest() {
    withBusy($("#grant-request"), function () {
      return api("POST", "/agent/report/token", {});
    }).then(function (data) {
      lastGrant = data.grant || "";
      var input = $("#grant-value");
      if (input) { input.value = lastGrant; }
      toast("Đã cấp phiếu quyền.", "success", "Runner");
    }).catch(function (err) {
      toast(err.message, "danger", "Runner");
    });
  }

  function handleGrantCopy() {
    var input = $("#grant-value");
    if (!input || !input.value) { toast("Chưa có phiếu quyền để sao chép.", "warning"); return; }
    var value = input.value;
    var done = function () { toast("Đã sao chép phiếu quyền.", "info"); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(value).then(done, function () {
        input.select();
        try { document.execCommand("copy"); done(); } catch (e) { toast("Không sao chép được.", "warning"); }
      });
    } else {
      input.select();
      try { document.execCommand("copy"); done(); } catch (e) { toast("Không sao chép được.", "warning"); }
    }
  }

  function handleReportView() {
    if (!lastGrant) {
      toast("Hãy xin phiếu quyền trước.", "warning", "Runner");
      return;
    }
    var out = $("#report-output");
    if (out) { out.classList.remove("text-muted"); setText(out, "Đang tải báo cáo…"); }
    // Enforced boundary: the caller can only ever read their OWN report.
    var path = "/agent/report?scope=self&grant=" + encodeURIComponent(lastGrant);
    withBusy($("#report-view"), function () {
      return api("GET", path);
    }).then(function (data) {
      setText(out, JSON.stringify(data, null, 2));
    }).catch(function (err) {
      setText(out, err.message);
      toast(err.message, "danger", "Runner");
    });
  }

  // --------------------------------------------------------------------------
  // health pill
  // --------------------------------------------------------------------------
  function checkHealth() {
    var pill = $("#health-pill");
    if (!pill) { return; }
    api("GET", "/health").then(function (data) {
      var ok = data && data.status === "ok";
      pill.classList.remove("badge-neutral", "badge-danger", "badge-success");
      pill.classList.add(ok ? "badge-success" : "badge-danger");
      pill.textContent = ok ? "Trực tuyến" : "Suy giảm";
    }).catch(function () {
      pill.classList.remove("badge-neutral", "badge-success");
      pill.classList.add("badge-danger");
      pill.textContent = "Ngoại tuyến";
    });
  }

  // --------------------------------------------------------------------------
  // theme
  // --------------------------------------------------------------------------
  function reflectThemeIcons(isDark) {
    var btn = $("#theme-toggle");
    if (!btn) { return; }
    btn.setAttribute("aria-pressed", isDark ? "true" : "false");
    var lightIcon = btn.querySelector(".theme-icon-light");
    var darkIcon = btn.querySelector(".theme-icon-dark");
    if (lightIcon) { lightIcon.classList.toggle("is-hidden", isDark); }
    if (darkIcon) { darkIcon.classList.toggle("is-hidden", !isDark); }
  }

  function applyTheme(theme) {
    var root = document.documentElement;
    if (theme === "light" || theme === "dark") { root.setAttribute("data-theme", theme); }
    else { root.removeAttribute("data-theme"); }
    reflectThemeIcons(theme === "dark");
  }

  function effectiveDark() {
    var root = document.documentElement;
    var attr = root.getAttribute("data-theme");
    if (attr === "dark") { return true; }
    if (attr === "light") { return false; }
    return window.matchMedia && window.matchMedia(DARK_Q).matches;
  }

  function initTheme() {
    var saved = load(THEME_KEY);
    if (saved === "light" || saved === "dark") { applyTheme(saved); }
    else { reflectThemeIcons(window.matchMedia && window.matchMedia(DARK_Q).matches); }
  }

  function handleThemeToggle() {
    var next = effectiveDark() ? "light" : "dark";
    applyTheme(next);
    store(THEME_KEY, next);
  }

  // --------------------------------------------------------------------------
  // sidebar + user menu chrome
  // --------------------------------------------------------------------------
  function handleSidebarToggle() {
    var shell = $("#app-view");
    if (!shell) { return; }
    if (window.matchMedia && window.matchMedia(MOBILE_Q).matches) {
      shell.classList.toggle("is-drawer-open");
    } else {
      shell.classList.toggle("is-collapsed");
    }
  }

  function handleUserMenuToggle(ev) {
    ev.stopPropagation();
    var menu = $("#user-menu");
    var btn = $("#user-menu-btn");
    if (!menu) { return; }
    var willShow = menu.classList.contains("is-hidden");
    menu.classList.toggle("is-hidden", !willShow);
    if (btn) { btn.setAttribute("aria-expanded", willShow ? "true" : "false"); }
  }

  function handleDocumentClick(ev) {
    var menu = $("#user-menu");
    var btn = $("#user-menu-btn");
    if (!menu || menu.classList.contains("is-hidden")) { return; }
    if (menu.contains(ev.target) || (btn && btn.contains(ev.target))) { return; }
    menu.classList.add("is-hidden");
    if (btn) { btn.setAttribute("aria-expanded", "false"); }
  }

  // --------------------------------------------------------------------------
  // wiring
  // --------------------------------------------------------------------------
  function on(sel, event, handler) {
    var elm = typeof sel === "string" ? $(sel) : sel;
    if (elm) { elm.addEventListener(event, handler); }
  }

  function wire() {
    // auth tabs
    $all("[data-auth-tab]").forEach(function (tab) {
      tab.addEventListener("click", function () {
        switchAuthTab(tab.getAttribute("data-auth-tab"));
      });
    });
    on("#login-form", "submit", handleLogin);
    on("#register-form", "submit", handleRegister);
    on("#logout-btn", "click", handleLogout);

    // chrome
    on("#theme-toggle", "click", handleThemeToggle);
    on("#sidebar-toggle", "click", handleSidebarToggle);
    on("#user-menu-btn", "click", handleUserMenuToggle);
    document.addEventListener("click", handleDocumentClick);

    // sidebar nav (let the hash change; router reacts)
    // research
    on("#research-form", "submit", handleResearch);
    on("#research-clear", "click", clearResearch);

    // docs
    on("#doc-create-form", "submit", handleDocCreate);
    on("#doc-refresh", "click", function () { loadMyDocs(); });
    on("#assistant-ask", "click", handleAssistantAsk);
    on("#assistant-summarize", "click", handleAssistantSummarize);
    bindToggle("toggle-cite", "cite");
    bindToggle("toggle-bullets", "bullets");

    // runner
    on("#grant-request", "click", handleGrantRequest);
    on("#grant-copy", "click", handleGrantCopy);
    on("#report-view", "click", handleReportView);

    // router
    window.addEventListener("hashchange", applyRoute);
  }

  function init() {
    initTheme();
    wire();

    var savedToken = load(TOKEN_KEY);
    var savedUser = load(USER_KEY);
    if (savedToken) {
      token = savedToken;
      username = savedUser || null;
      showAppShell();
    } else {
      switchAuthTab("login");
      showAuth();
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();

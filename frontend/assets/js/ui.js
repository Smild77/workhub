/*
 * WorkHub shared UI: Alpine stores (me, bell, toast), the header component and small helpers.
 * Page components live in pages/*.js
 */
(function () {
  "use strict";

  // Translated text for an ApiError: errors.<code> if we have it, else the server's English message.
  window.errorText = function (err) {
    var code = err && err.code;
    var key = "errors." + code;
    if (code && i18n.has(key)) return i18n.t(key);
    return (err && err.message) || i18n.t("errors.server_error");
  };

  // Same for one entry of err.errors[] ({field, code, message}).
  window.fieldErrorText = function (e) {
    var key = "errors." + e.code;
    return i18n.has(key) ? i18n.t(key) : e.message || e.code;
  };

  // Send the browser to the forced password change page and back to where it was afterwards.
  function goToPasswordChange() {
    location.replace("/change-password.html?next=" + encodeURIComponent(location.pathname + location.search));
  }

  window.storage = {
    get: function (key) { try { return window.localStorage.getItem(key); } catch (e) { return null; } },
    set: function (key, value) { try { window.localStorage.setItem(key, value); } catch (e) { /* ignore */ } },
    remove: function (key) { try { window.localStorage.removeItem(key); } catch (e) { /* ignore */ } },
  };

  // The one same-site check (used by the login ?next= and by safeUrl). Resolves like a browser does
  // (tabs and newlines are dropped, a backslash counts as a slash), then accepts only our own origin.
  // Returns "path?query#hash", or `fallback` for anything else.
  window.sameSitePath = function (url, fallback) {
    if (typeof url !== "string" || !url) return fallback;
    try {
      var u = new URL(url, location.origin);
      return u.origin === location.origin ? u.pathname + u.search + u.hash : fallback;
    } catch (e) {
      return fallback;
    }
  };

  // Only follow URLs that stay on this site.
  window.safeUrl = function (url) {
    return window.sameSitePath(url, "#");
  };

  // ---- Form drafts kept on this device (long forms) --------------------------------------------
  // var d = formDraft("wh-draft:x"); d.read() -> saved state or null; d.schedule(state, cb) saves
  // shortly after the last change; d.clear() after a successful send. Never holds files or passwords.
  var DRAFT_DAYS = 7;
  window.formDraft = function (key) {
    // Drafts are per person: what one user typed must not appear in another user's pane.
    if (window.whViewAs && whViewAs.id()) key += ":as" + whViewAs.id();
    var timer = null;
    return {
      read: function () {
        try {
          var o = JSON.parse(storage.get(key) || "null");
          return o && o.d && Date.now() - o.t < DRAFT_DAYS * 86400000 ? o.d : null;
        } catch (e) { return null; }
      },
      schedule: function (state, done) {
        clearTimeout(timer);
        timer = setTimeout(function () {
          storage.set(key, JSON.stringify({ t: Date.now(), d: state }));
          if (done) done();
        }, 600);
      },
      clear: function () { clearTimeout(timer); storage.remove(key); },
    };
  };

  // ---- Passwords (admin screens) ---------------------------------------------------------------
  // randomPassword(12): letters and digits without look-alikes (0 O 1 l I), always at least one of each.
  window.randomPassword = function (length) {
    length = length || 12;
    var letters = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz";
    var digits = "23456789";
    var all = letters + digits;
    function pick(chars) {
      var buf = new Uint32Array(1);
      var limit = Math.floor(4294967296 / chars.length) * chars.length; // no modulo bias
      do { crypto.getRandomValues(buf); } while (buf[0] >= limit);
      return chars.charAt(buf[0] % chars.length);
    }
    var out;
    do {
      out = "";
      for (var i = 0; i < length; i++) out += pick(all);
    } while (!/[A-Za-z]/.test(out) || !/[0-9]/.test(out));
    return out;
  };

  // copyText(text) -> Promise<boolean>. Uses the clipboard API; on plain http (intranet) falls back to selecting a textarea.
  window.copyText = function (text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text).then(function () { return true; }, function () { return false; });
    }
    var ta = document.createElement("textarea");
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    document.body.removeChild(ta);
    return Promise.resolve(ok);
  };

  // ---- Confirm dialog -------------------------------------------------------------------------
  // confirmDialog({title, message, confirm, cancel, danger}) -> Promise<boolean>. Texts are already
  // translated (pass i18n.t(...)). A native <dialog> gives the focus trap, Esc and the inert page behind it.
  // Focus starts on Cancel for dangerous actions so Enter never deletes by accident.
  window.confirmDialog = function (opts) {
    opts = opts || {};
    return new Promise(function (resolve) {
      var dlg = document.createElement("dialog");
      dlg.className = "wh-dialog";
      dlg.setAttribute("aria-labelledby", "wh-dlg-title");
      var body = document.createElement("div");
      body.className = "wh-body";
      var h = document.createElement("h2");
      h.id = "wh-dlg-title";
      h.textContent = opts.title || i18n.t("confirm.title");
      var p = document.createElement("p");
      p.textContent = opts.message || "";
      body.appendChild(h);
      if (opts.message) body.appendChild(p);
      var actions = document.createElement("div");
      actions.className = "wh-actions";
      var no = document.createElement("button");
      no.type = "button";
      no.className = "btn secondary";
      no.textContent = opts.cancel || i18n.t("common.cancel");
      var yes = document.createElement("button");
      yes.type = "button";
      yes.className = "btn " + (opts.danger === false ? "" : "danger-solid");
      yes.textContent = opts.confirm || i18n.t("confirm.yes");
      actions.appendChild(no);
      actions.appendChild(yes);
      dlg.appendChild(body);
      dlg.appendChild(actions);
      var answer = false;
      no.addEventListener("click", function () { dlg.close(); });
      yes.addEventListener("click", function () { answer = true; dlg.close(); });
      // Esc fires "cancel" then "close"; a click on the backdrop lands on the dialog element itself.
      dlg.addEventListener("click", function (e) { if (e.target === dlg) dlg.close(); });
      dlg.addEventListener("close", function () {
        dlg.remove();
        resolve(answer);
      });
      document.body.appendChild(dlg);
      if (typeof dlg.showModal === "function") dlg.showModal();
      else dlg.setAttribute("open", "");
      (opts.danger === false ? yes : no).focus();
    });
  };

  // Icon names (see the sprite in partials/header.html) for each module key.
  var MODULE_ICONS = { maintenance: "wrench", review: "review", documents: "forms" };
  window.moduleIcon = function (key) { return MODULE_ICONS[key] || "forms"; };
  // Module label: our own translation when we have it, else the name the server gives (modules in the registry).
  window.moduleName = function (m) {
    var key = "modules." + m.key;
    return i18n.has(key) ? i18n.t(key) : m.name || m.key;
  };

  document.addEventListener("alpine:init", function () {
    // ---- Who am I -------------------------------------------------------------
    Alpine.store("me", {
      data: null, // null until /api/me answered (and when logged out)
      loaded: false,
      _promise: null,
      // Call from any component: the request is made once, everybody waits for the same answer.
      load: function () {
        var self = this;
        if (!self._promise) {
          self._promise = api.get("/me").then(
            function (me) {
              self.data = me;
              self.loaded = true;
              // An administrator set this password: choose your own before anything else.
              if (me.must_change_password && location.pathname !== "/change-password.html") {
                goToPasswordChange();
                return new Promise(function () {}); // the page is leaving
              }
              // The account language wins over what this browser remembered.
              if (window.whTheme) whTheme.fromProfile(me.theme);
              if (me.language && me.language !== i18n.lang) return i18n.setLanguage(me.language, { persist: false }).then(function () { return me; });
              return me;
            },
            function (err) {
              self.loaded = true;
              if (err.status === 401) return null; // login page: simply not logged in
              throw err;
            }
          );
        }
        return self._promise;
      },
      // Access level (0-3) to one module.
      level: function (key) {
        var m = this.data && this.data.modules.filter(function (x) { return x.key === key; })[0];
        return m ? m.level : 0;
      },
    });

    // ---- Branding (public /api/config: works on the login page too) -----------------------------
    var BRAND_KEY = "wh-brand";
    Alpine.store("config", {
      siteName: storage.get(BRAND_KEY) || "WorkHub",
      load: function () {
        var self = this;
        return fetch("/api/config", { credentials: "same-origin", headers: { Accept: "application/json" } })
          .then(function (r) { return r.ok ? r.json() : null; })
          .then(function (c) {
            if (!c) return;
            self.siteName = c.site_name || "WorkHub";
            storage.set(BRAND_KEY, self.siteName);
            if (window.whTheme) whTheme.setAccent(c.accent);
          }, function () { /* keep defaults */ });
      },
    });
    Alpine.store("config").load();

    // ---- Notification bell ------------------------------------------------------
    Alpine.store("bell", {
      count: 0,
      _timer: null,
      refresh: function () {
        var self = this;
        return api.get("/notifications/count").then(function (r) { self.count = r.unread; }, function () { /* keep old number */ });
      },
      start: function (initial) {
        var self = this;
        if (typeof initial === "number") self.count = initial;
        self.stop();
        self._timer = setInterval(function () { if (!document.hidden) self.refresh(); }, 30000);
      },
      stop: function () {
        if (this._timer) clearInterval(this._timer);
        this._timer = null;
      },
    });
    // Phone was asleep / tab was in the background: refresh as soon as it is visible again.
    document.addEventListener("visibilitychange", function () {
      var bell = Alpine.store("bell");
      if (!document.hidden && bell._timer) bell.refresh();
    });

    // ---- Toast ------------------------------------------------------------------
    Alpine.store("toast", {
      message: "",
      kind: "success", // success | error
      _timer: null,
      show: function (message, kind) {
        var self = this;
        self.message = message;
        self.kind = kind || "success";
        clearTimeout(self._timer);
        self._timer = setTimeout(function () { self.message = ""; }, 4000);
      },
    });

    // A message left by the page we just came from (e.g. "draft deleted"): shown once.
    var flash = storage.get("wh-flash");
    if (flash) {
      storage.remove("wh-flash");
      setTimeout(function () { Alpine.store("toast").show(i18n.t(flash)); }, 400);
    }

    // ---- Header ----------------------------------------------------------------
    Alpine.data("appShell", function () {
      return {
        init: function () {
          var self = this;
          self.themePref = whTheme.pref();
          whTheme.onChange(function (pref) { self.themePref = pref; });
          self.sideOpen = whSide.isOpen();
          whSide.onChange(function (open) { self.sideOpen = open; });
          Alpine.store("me").load().then(function (me) {
            if (me) Alpine.store("bell").start(me.unread);
          });
        },
        get me() { return Alpine.store("me").data; },
        framed: framed,
        get lang() { return Alpine.store("i18n").lang; },
        get brandName() { return Alpine.store("config").siteName; },
        get brandMark() { return (Alpine.store("config").siteName || "W").trim().charAt(0).toUpperCase(); },
        // Modules that are ready (hidden: not-ready ones are dead links) for the side menu and the phone tabs.
        get readyModules() { return this.modules.filter(function (m) { return m.ready && m.path; }); },
        // ---- Theme button: System -> Light -> Dark
        themePref: "system",
        get themeIcon() { return "#i-" + ({ system: "monitor", light: "sun", dark: "moon" }[this.themePref] || "monitor"); },
        get themeLabel() {
          Alpine.store("i18n").lang; // re-render on language change
          return i18n.t("theme.label", { mode: i18n.t("theme." + this.themePref) });
        },
        cycleTheme: function () {
          var next = whTheme.next();
          whTheme.set(next);
          this.themePref = next;
          if (this.me) api.put("/me/theme", { theme: next }).catch(function () { /* local choice still works */ });
        },
        // ---- Side menu: open or icons only (sidebar.js)
        sideOpen: true,
        get sideLabel() { return this.$t(this.sideOpen ? "nav.side_close" : "nav.side_open"); },
        toggleSide: function () { whSide.toggle(); },
        // Tooltip with the name, needed only while the names are hidden.
        sideTip: function (text) { return this.sideOpen ? null : text; },
        // ---- Main colour of this browser: "" = the company colour from the server
        accentPick: whTheme.accentPick(),
        get accents() {
          this.accentPick; // re-render after a click
          return [
            { key: "company", own: "", hex: whTheme.companyAccent() },
            { key: "blue", own: "#1f5fa8", hex: "#1f5fa8" },
            { key: "teal", own: "#0f6c74", hex: "#0f6c74" },
            { key: "slate", own: "#3b4653", hex: "#3b4653" },
          ];
        },
        pickAccent: function (hex) { whTheme.pickAccent(hex); this.accentPick = hex; },
        // Side menu below "my work": the modules in groups. `group` is the heading, on the first entry of a group.
        get menu() {
          var self = this, p = location.pathname, out = [];
          var machines = p.indexOf("/maintenance/machine") === 0 || p.indexOf("/maintenance/qr-sheet") === 0;
          var add = function (group, items) {
            items.forEach(function (i, n) { i.group = n || !group ? "" : self.$t("nav.groups." + group); out.push(i); });
          };
          var entry = function (m) {
            return { path: m.path, label: self.$t("modules." + m.key), icon: self.icon(m.key), active: self.isActive(m) && !(m.key === "maintenance" && machines) };
          };
          var by = function (keys) { return self.readyModules.filter(function (m) { return keys.indexOf(m.key) >= 0; }); };
          add("", by(["maintenance"]).map(entry)); // same group as "my work"
          add("documents", by(["review", "documents"]).map(entry));
          if (by(["maintenance"]).length) {
            add("plant", [
              { path: "/maintenance/machines.html", label: self.$t("maintenance.nav.machines"), icon: "#i-machine", active: machines },
              { path: "/maintenance/board.html", label: self.$t("maintenance.nav.board"), icon: "#i-monitor", active: false },
            ]);
          }
          add("more", self.readyModules.filter(function (m) { return ["maintenance", "review", "documents"].indexOf(m.key) < 0; }).map(entry));
          return out;
        },
        // Menu entries: "my work" is added in the HTML, these are the modules.
        get modules() { return this.me ? this.me.modules.slice().sort(function (a, b) { return a.order - b.order; }) : []; },
        isHome: function () { return location.pathname === "/" || location.pathname === "/index.html"; },
        isActive: function (m) { return !!m.path && location.pathname.indexOf(m.path) === 0; },
        icon: function (key) { return "#i-" + moduleIcon(key); },
        switchLang: function (lang) { if (lang !== this.lang) i18n.setLanguage(lang); },
        logout: function () {
          api.self.post("/auth/logout").then(
            function () { whViewAs.clear(); location.href = "/login.html"; },
            function (err) { Alpine.store("toast").show(errorText(err), "error"); }
          );
        },
      };
    });
  });

  // ---- View as: banner, "use as" dialog, menu entries (superusers, when the server allows it) ----
  var framed = window.self !== window.top; // a pane of the side by side page
  document.addEventListener("alpine:init", function () {
    Alpine.data("viewAsBanner", function () {
      return {
        framed: framed,
        init: function () { if (whViewAs.id()) Alpine.store("me").load(); },
        get me() { return Alpine.store("me").data; },
        stop: function () {
          whViewAs.clear();
          location.href = "/";
        },
      };
    });
    Alpine.data("viewAsDialog", function () {
      return {
        q: "",
        users: [],
        busy: false,
        error: "",
        open: function () {
          this.q = "";
          this.error = "";
          this.$refs.dlg.showModal();
          this.search();
        },
        search: function () {
          var self = this, q = self.q;
          self.busy = true;
          searchViewAsUsers(q).then(
            function (users) { if (q === self.q) { self.users = users; self.busy = false; self.error = ""; } },
            function (err) { self.busy = false; self.error = errorText(err); }
          );
        },
        use: function (user) {
          whViewAs.set(user.id);
          location.href = "/"; // the current page may be closed to them
        },
      };
    });
  });

  // Active users who can be used (never a superuser), asked for as yourself.
  window.searchViewAsUsers = function (q) {
    return api.self.get("/admin/users", { q: q, status: "active", size: 100 }).then(function (r) {
      return r.items.filter(function (u) { return !u.is_superuser; });
    });
  };
  window.whFramed = framed;

  // Login page: just the theme button (the header is not on that page).
  document.addEventListener("alpine:init", function () {
    Alpine.data("themeButton", function () {
      return {
        pref: window.whTheme ? whTheme.pref() : "system",
        init: function () {
          var self = this;
          if (window.whTheme) whTheme.onChange(function (pref) { self.pref = pref; });
        },
        get icon() { return "#i-" + ({ system: "monitor", light: "sun", dark: "moon" }[this.pref] || "monitor"); },
        get label() {
          Alpine.store("i18n").lang;
          return i18n.t("theme.label", { mode: i18n.t("theme." + this.pref) });
        },
        cycle: function () { whTheme.set(whTheme.next()); },
      };
    });
  });

  // A list with the opened row next to it. On a narrow screen there is no panel and a row opens its own page.
  var PANEL_KEY = "wh-panel";
  window.whPanel = {
    wide: function () { return window.matchMedia("(min-width: 1200px)").matches; },
    // A click on a row: true = show it in the panel (the link is not followed). Ctrl/middle click still opens a tab.
    take: function (e) {
      if (!this.wide() || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return false;
      e.preventDefault();
      storage.remove(PANEL_KEY);
      return true;
    },
    closed: function () { storage.set(PANEL_KEY, "closed"); },
    // After loading: keep the opened row if it is still listed, else open the first one (unless the panel was closed).
    keep: function (no, rows) {
      if (!this.wide() || storage.get(PANEL_KEY) === "closed") return "";
      if (rows.some(function (r) { return r.number === no; })) return no;
      return rows.length ? rows[0].number : "";
    },
  };

  // Close the (?) tips and the small menus when tapping somewhere else.
  document.addEventListener("click", function (e) {
    document.querySelectorAll("details.tip[open], details.user-menu[open], details.look-menu[open]").forEach(function (d) {
      if (!d.contains(e.target)) d.removeAttribute("open");
    });
    var side = document.querySelector(".topbar-inner");
    if (side && whSide.isOver() && !side.contains(e.target)) whSide.close();
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && window.whSide && whSide.isOver()) whSide.close();
  });
})();

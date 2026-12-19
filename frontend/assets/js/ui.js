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

  window.storage = {
    get: function (key) { try { return window.localStorage.getItem(key); } catch (e) { return null; } },
    set: function (key, value) { try { window.localStorage.setItem(key, value); } catch (e) { /* ignore */ } },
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

  // Icon names (see the sprite in partials/header.html) for each module key.
  var MODULE_ICONS = { maintenance: "wrench", review: "review", documents: "forms" };
  window.moduleIcon = function (key) { return MODULE_ICONS[key] || "forms"; };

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
              // The account language wins over what this browser remembered.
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

    // ---- Header ----------------------------------------------------------------
    Alpine.data("appShell", function () {
      return {
        init: function () {
          var self = this;
          Alpine.store("me").load().then(function (me) {
            if (me) Alpine.store("bell").start(me.unread);
          });
        },
        get me() { return Alpine.store("me").data; },
        get lang() { return Alpine.store("i18n").lang; },
        // Menu entries: "my work" is added in the HTML, these are the modules.
        get modules() { return this.me ? this.me.modules.slice().sort(function (a, b) { return a.order - b.order; }) : []; },
        isHome: function () { return location.pathname === "/" || location.pathname === "/index.html"; },
        isActive: function (m) { return !!m.path && location.pathname.indexOf(m.path) === 0; },
        icon: function (key) { return "#i-" + moduleIcon(key); },
        switchLang: function (lang) { if (lang !== this.lang) i18n.setLanguage(lang); },
        logout: function () {
          api.post("/auth/logout").then(
            function () { location.href = "/login.html"; },
            function (err) { Alpine.store("toast").show(errorText(err), "error"); }
          );
        },
      };
    });
  });

  // Close the (?) tips and the user menu when tapping somewhere else.
  document.addEventListener("click", function (e) {
    document.querySelectorAll("details.tip[open], details.user-menu[open]").forEach(function (d) {
      if (!d.contains(e.target)) d.removeAttribute("open");
    });
  });
})();

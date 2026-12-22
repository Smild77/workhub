/*
 * WorkHub API client. All pages talk to the server only through this file.
 *   api.get("/me")                 api.get("/notifications", {page: 2})
 *   api.post("/auth/login", {...}) api.put / api.patch / api.del
 *   api.upload("/me/signature", formData)   api.download(path[, jsonBody]) -> {blob, filename}
 * Errors are thrown as ApiError {status, code, message, errors, retryAfter}.
 * A 401 sends the browser to the login page (and the promise never settles).
 */
(function () {
  "use strict";

  var BASE = "/api";
  var TIMEOUT_MS = 20000;

  // ---- View as (docs/ARCHITECTURE.md) -----------------------------------------------------------
  // The chosen user lives in window.name: one value per tab and per iframe pane, kept while moving
  // between pages (sessionStorage is shared by same-origin panes, so it cannot be used). ?as=<id>
  // sets it and is then removed from the address.
  var AS_PREFIX = "wh-as:";
  function storedAs() {
    var m = /^wh-as:(\d+)$/.exec(window.name || "");
    return m ? m[1] : "";
  }
  function clearAs() {
    if (storedAs()) window.name = "";
  }
  var query = new URLSearchParams(location.search);
  if (query.has("as")) {
    if (/^\d+$/.test(query.get("as"))) window.name = AS_PREFIX + query.get("as");
    query.delete("as");
    var rest = query.toString();
    history.replaceState(history.state, "", location.pathname + (rest ? "?" + rest : "") + location.hash);
  }
  // Logging in and the side by side page are always yourself.
  if (location.pathname === "/login.html" || location.pathname === "/settings/multiview.html") clearAs();
  // Fixed for the life of this page, so what it shows and who it sends as always agree.
  var ACTING = storedAs();
  // "Back" can bring an older page out of the browser's cache: load it again if the choice changed.
  window.addEventListener("pageshow", function (e) {
    if (e.persisted && storedAs() !== ACTING) location.reload();
  });
  window.whViewAs = {
    id: function () { return ACTING; },
    set: function (id) { window.name = AS_PREFIX + id; },
    clear: clearAs,
  };

  function ApiError(status, body, retryAfter) {
    body = body || {};
    this.name = "ApiError";
    this.status = status;
    this.code = body.code || "server_error";
    this.message = body.message || "Request failed";
    // 422 from multipart forms may name fields "form.title": the input is looked up by "title".
    this.errors = (body.errors || []).map(function (e) {
      return e && typeof e.field === "string" ? Object.assign({}, e, { field: e.field.replace(/^(?:(?:form|body|payload|file)\.)+/, "") }) : e;
    });
    this.retryAfter = retryAfter || 0;
  }
  ApiError.prototype = Object.create(Error.prototype);
  ApiError.prototype.constructor = ApiError;

  function cookie(name) {
    var m = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
    return m ? decodeURIComponent(m[1]) : "";
  }

  // The csrftoken cookie is set by GET /api/auth/csrf (or any earlier page view).
  function csrfToken(force) {
    var token = force ? "" : cookie("csrftoken");
    if (token) return Promise.resolve(token);
    return fetch(BASE + "/auth/csrf", { credentials: "same-origin" }).then(function () {
      return cookie("csrftoken");
    });
  }

  function qs(params) {
    if (!params) return "";
    var parts = [];
    Object.keys(params).forEach(function (k) {
      var v = params[k];
      if (v === undefined || v === null || v === "") return;
      parts.push(encodeURIComponent(k) + "=" + encodeURIComponent(v));
    });
    return parts.length ? "?" + parts.join("&") : "";
  }

  function goToLogin() {
    if (location.pathname === "/login.html") return;
    location.href = "/login.html?next=" + encodeURIComponent(location.pathname + location.search);
  }

  // The file name the server suggests (Content-Disposition, UTF-8 form first).
  function fileNameOf(res) {
    var h = res.headers.get("Content-Disposition") || "";
    var m = /filename\*=UTF-8''([^;]+)/i.exec(h) || /filename="?([^";]+)"?/i.exec(h);
    if (!m) return "";
    try { return decodeURIComponent(m[1]); } catch (e) { return m[1]; }
  }

  function send(method, path, body, isForm, retried, asFile, asSelf) {
    var unsafe = method !== "GET";
    var prepare = unsafe ? csrfToken(retried) : Promise.resolve("");
    return prepare.then(function (token) {
      var ctrl = new AbortController();
      var timer = setTimeout(function () { ctrl.abort(); }, TIMEOUT_MS);
      var headers = { Accept: "application/json" };
      var init = { method: method, credentials: "same-origin", signal: ctrl.signal, headers: headers };
      if (unsafe) headers["X-CSRFToken"] = token;
      var actingAs = asSelf ? "" : ACTING;
      if (actingAs) headers["X-WorkHub-As"] = actingAs;
      if (body !== undefined && body !== null) {
        if (isForm) init.body = body; // browser sets the multipart boundary
        else {
          headers["Content-Type"] = "application/json";
          init.body = JSON.stringify(body);
        }
      }
      return fetch(path, init)
        .then(function (res) {
          clearTimeout(timer);
          if (asFile && res.ok) return res.blob().then(function (blob) { return { blob: blob, filename: fileNameOf(res) }; });
          return res.text().then(function (text) {
            var json = null;
            try { json = text ? JSON.parse(text) : null; } catch (e) { json = null; }
            if (res.ok) return json;
            var err = new ApiError(res.status, json || { code: "server_error" }, parseInt(res.headers.get("Retry-After") || "0", 10));
            if (res.status === 401) {
              goToLogin();
              if (location.pathname !== "/login.html") return new Promise(function () {}); // page is leaving
            }
            // An administrator set this password: only the change-password page works until it is changed.
            if (res.status === 403 && err.code === "password_change_required" && location.pathname !== "/change-password.html") {
              location.replace("/change-password.html?next=" + encodeURIComponent(location.pathname + location.search));
              return new Promise(function () {}); // page is leaving
            }
            // The server no longer lets this tab act as that user: go back to being yourself.
            if (actingAs && res.status === 403 && (err.code === "view_as_not_allowed" || err.code === "view_as_target_not_allowed")) {
              clearAs();
              try { localStorage.setItem("wh-flash", "view_as.ended"); } catch (e) { /* ignore */ }
              location.reload();
              return new Promise(function () {}); // page is leaving
            }
            // Stale CSRF cookie (e.g. after login): fetch a fresh one and try once more.
            if (res.status === 403 && err.code === "csrf_failed" && !retried) return send(method, path, body, isForm, true, asFile, asSelf);
            throw err;
          });
        })
        .catch(function (e) {
          clearTimeout(timer);
          if (e instanceof ApiError) throw e;
          throw new ApiError(0, { code: "network", message: "Network error" });
        });
    });
  }

  window.ApiError = ApiError;
  window.api = {
    // As the logged-in person, even in a tab that is using the site as someone else.
    self: {
      get: function (path, params) { return send("GET", BASE + path + qs(params), undefined, false, false, false, true); },
      post: function (path, body) { return send("POST", BASE + path, body === undefined ? {} : body, false, false, false, true); },
    },
    get: function (path, params) { return send("GET", BASE + path + qs(params)); },
    post: function (path, body) { return send("POST", BASE + path, body === undefined ? {} : body); },
    put: function (path, body) { return send("PUT", BASE + path, body === undefined ? {} : body); },
    patch: function (path, body) { return send("PATCH", BASE + path, body === undefined ? {} : body); },
    del: function (path) { return send("DELETE", BASE + path); },
    upload: function (path, formData) { return send("POST", BASE + path, formData, true); },
    // A file answer: resolves {blob, filename}; errors come as ApiError like everywhere else.
    download: function (path, body) { return send(body === undefined ? "GET" : "POST", BASE + path, body, false, false, true); },
  };
})();

/*
 * WorkHub API client. All pages talk to the server only through this file.
 *   api.get("/me")                 api.get("/notifications", {page: 2})
 *   api.post("/auth/login", {...}) api.put / api.patch / api.del
 *   api.upload("/me/signature", formData)
 * Errors are thrown as ApiError {status, code, message, errors, retryAfter}.
 * A 401 sends the browser to the login page (and the promise never settles).
 */
(function () {
  "use strict";

  var BASE = "/api";
  var TIMEOUT_MS = 20000;

  function ApiError(status, body, retryAfter) {
    body = body || {};
    this.name = "ApiError";
    this.status = status;
    this.code = body.code || "server_error";
    this.message = body.message || "Request failed";
    this.errors = body.errors || [];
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

  function send(method, path, body, isForm, retried) {
    var unsafe = method !== "GET";
    var prepare = unsafe ? csrfToken(retried) : Promise.resolve("");
    return prepare.then(function (token) {
      var ctrl = new AbortController();
      var timer = setTimeout(function () { ctrl.abort(); }, TIMEOUT_MS);
      var headers = { Accept: "application/json" };
      var init = { method: method, credentials: "same-origin", signal: ctrl.signal, headers: headers };
      if (unsafe) headers["X-CSRFToken"] = token;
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
          return res.text().then(function (text) {
            var json = null;
            try { json = text ? JSON.parse(text) : null; } catch (e) { json = null; }
            if (res.ok) return json;
            var err = new ApiError(res.status, json || { code: "server_error" }, parseInt(res.headers.get("Retry-After") || "0", 10));
            if (res.status === 401) {
              goToLogin();
              if (location.pathname !== "/login.html") return new Promise(function () {}); // page is leaving
            }
            // Stale CSRF cookie (e.g. after login): fetch a fresh one and try once more.
            if (res.status === 403 && err.code === "csrf_failed" && !retried) return send(method, path, body, isForm, true);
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
    get: function (path, params) { return send("GET", BASE + path + qs(params)); },
    post: function (path, body) { return send("POST", BASE + path, body === undefined ? {} : body); },
    put: function (path, body) { return send("PUT", BASE + path, body === undefined ? {} : body); },
    patch: function (path, body) { return send("PATCH", BASE + path, body === undefined ? {} : body); },
    del: function (path) { return send("DELETE", BASE + path); },
    upload: function (path, formData) { return send("POST", BASE + path, formData, true); },
  };
})();

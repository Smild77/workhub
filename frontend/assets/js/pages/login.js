// Login page.
function loginPage() {
  // Only same-site paths are allowed as ?next= (blocks https://evil.example and //evil.example).
  function nextUrl() {
    var next = new URLSearchParams(location.search).get("next") || "/";
    return next.charAt(0) === "/" && next.charAt(1) !== "/" && next.charAt(1) !== "\\" ? next : "/";
  }
  return {
    username: "",
    password: "",
    busy: false,
    error: "",
    _lastError: null, // kept so the message can be re-translated when the language changes

    init: function () {
      var self = this;
      // Already logged in? Skip the form.
      Alpine.store("me").load().then(function (me) { if (me) location.replace(nextUrl()); }, function () {});
      // Re-translate a shown error when the language switch is used.
      this.$watch("$store.i18n.lang", function () { if (self._lastError) self.error = self.message(self._lastError); });
    },

    message: function (err) {
      if (err.code === "too_many_attempts") {
        var minutes = Math.max(1, Math.ceil((err.retryAfter || 60) / 60));
        return i18n.t("errors.too_many_attempts", { minutes: minutes });
      }
      return errorText(err);
    },

    submit: function () {
      var self = this;
      if (self.busy) return;
      self.error = "";
      self._lastError = null;
      if (!self.username.trim() || !self.password) {
        self._lastError = { code: "required" };
        self.error = self.message(self._lastError);
        return;
      }
      self.busy = true;
      api.post("/auth/login", { username: self.username.trim(), password: self.password }).then(
        function () { location.href = nextUrl(); },
        function (err) {
          self.busy = false;
          self.password = "";
          self._lastError = err;
          self.error = self.message(err);
        }
      );
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("loginPage", loginPage); });

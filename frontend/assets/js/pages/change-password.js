// Forced password change: shown when an administrator created the account or reset the password.
function changePasswordPage() {
  function nextUrl() {
    var next = window.sameSitePath(new URLSearchParams(location.search).get("next"), "/");
    return next.indexOf("/change-password.html") === 0 ? "/" : next;
  }
  return {
    ready: false,
    old: "",
    next: "",
    confirm: "",
    busy: false,
    errors: {},
    general: [],

    init: function () {
      var self = this;
      Alpine.store("me").load().then(function (me) {
        if (!me) return; // not logged in: the api client already sends to the login page
        if (!me.must_change_password) { location.replace(nextUrl()); return; }
        self.ready = true;
      }, function (err) { self.ready = true; self.general = [errorText(err)]; });
    },

    submit: function () {
      var self = this;
      self.errors = {};
      self.general = [];
      if (!self.old) self.errors.old_password = i18n.t("errors.required");
      if (!self.next) self.errors.new_password = i18n.t("errors.required");
      else if (self.next !== self.confirm) self.errors.confirm = i18n.t("profile.password_mismatch");
      if (Object.keys(self.errors).length) return;
      self.busy = true;
      api.post("/auth/password", { old_password: self.old, new_password: self.next }).then(
        function () { location.replace(nextUrl()); },
        function (err) {
          self.busy = false;
          if (err.errors && err.errors.length) {
            err.errors.forEach(function (e) {
              var text = fieldErrorText(e);
              if (e.field === "old_password") self.errors.old_password = text;
              else if (e.field === "new_password") self.errors.new_password = text;
              else self.general.push(text);
            });
          } else if (err.code === "too_many_attempts") {
            self.general.push(i18n.t("errors.too_many_attempts", { minutes: Math.max(1, Math.ceil((err.retryAfter || 60) / 60)) }));
          } else self.general.push(errorText(err));
        }
      );
    },

    logout: function () {
      api.post("/auth/logout").then(
        function () { location.href = "/login.html"; },
        function (err) { Alpine.store("toast").show(errorText(err), "error"); }
      );
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("changePasswordPage", changePasswordPage); });

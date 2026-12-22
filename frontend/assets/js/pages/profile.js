// Profile: account info, language, password, signature, API tokens.
function profilePage() {
  var MAX_SIG = 1024 * 1024;
  return {
    pw: { old: "", next: "", confirm: "", busy: false, errors: {}, general: [] },
    sig: { busy: false, error: "", url: "" },
    dept: { value: "", busy: false, error: "" },
    tok: { list: [], name: "", days: "", busy: false, error: "", created: "", copied: false },

    get me() { return Alpine.store("me").data; },

    init: function () {
      var self = this;
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        self.showSignature();
        self.dept.value = me.department || "";
        self.loadTokens();
      });
    },

    // ----- password
    changePassword: function () {
      var self = this, pw = self.pw;
      pw.errors = {};
      pw.general = [];
      if (!pw.old) pw.errors.old_password = i18n.t("errors.required");
      if (!pw.next) pw.errors.new_password = i18n.t("errors.required");
      else if (pw.next !== pw.confirm) pw.errors.confirm = i18n.t("profile.password_mismatch");
      if (Object.keys(pw.errors).length) return;
      pw.busy = true;
      api.post("/auth/password", { old_password: pw.old, new_password: pw.next }).then(
        function () {
          pw.busy = false;
          pw.old = pw.next = pw.confirm = "";
          Alpine.store("toast").show(i18n.t("profile.password_changed"));
        },
        function (err) {
          pw.busy = false;
          if (err.errors && err.errors.length) {
            err.errors.forEach(function (e) {
              var text = fieldErrorText(e);
              if (e.field === "old_password") pw.errors.old_password = text;
              else if (e.field === "new_password") pw.errors.new_password = text;
              else pw.general.push(text); // password rules come without a field
            });
          } else pw.general.push(errorText(err));
        }
      );
    },

    // ----- department (printed on the document forms)
    saveDepartment: function () {
      var self = this, dept = self.dept;
      dept.error = "";
      dept.busy = true;
      api.put("/me/department", { department: dept.value.trim() }).then(
        function () {
          dept.busy = false;
          if (self.me) self.me.department = dept.value.trim();
          Alpine.store("toast").show(i18n.t("profile.department_saved"));
        },
        function (err) { dept.busy = false; dept.error = err.errors && err.errors.length ? fieldErrorText(err.errors[0]) : errorText(err); }
      );
    },

    // ----- signature
    showSignature: function () {
      var sig = this.sig;
      // An <img> cannot send the view-as header, so fetch the picture through api.js then.
      if (!whViewAs.id()) sig.url = "/api/me/signature?v=" + Date.now(); // bypass the browser cache
      else if (this.me.has_signature) api.download("/me/signature").then(function (r) { sig.url = URL.createObjectURL(r.blob); });
    },

    uploadSignature: function () {
      var self = this, sig = self.sig;
      var file = self.$refs.sigfile.files[0];
      sig.error = "";
      if (!file) { sig.error = i18n.t("profile.signature_choose"); return; }
      if (!/\.(png|jpe?g|webp)$/i.test(file.name)) { sig.error = i18n.t("errors.invalid_file_type"); return; }
      if (file.size > MAX_SIG) { sig.error = i18n.t("errors.file_too_large"); return; }
      var form = new FormData();
      form.append("file", file);
      sig.busy = true;
      api.upload("/me/signature", form).then(
        function () {
          sig.busy = false;
          self.$refs.sigfile.value = "";
          self.me.has_signature = true;
          self.showSignature();
          Alpine.store("toast").show(i18n.t("profile.signature_saved"));
        },
        function (err) { sig.busy = false; sig.error = errorText(err.errors && err.errors[0] ? { code: err.errors[0].code, message: err.message } : err); }
      );
    },

    removeSignature: function () {
      var self = this, sig = self.sig;
      confirmDialog({ message: i18n.t("profile.signature_remove_confirm"), confirm: i18n.t("profile.signature_remove") }).then(function (ok) {
        if (!ok) return;
        sig.busy = true;
        sig.error = "";
        api.del("/me/signature").then(
          function () {
            sig.busy = false;
            self.me.has_signature = false;
            Alpine.store("toast").show(i18n.t("profile.signature_removed"));
          },
          function (err) { sig.busy = false; sig.error = errorText(err); }
        );
      });
    },

    // ----- tokens
    loadTokens: function () {
      var self = this;
      return api.get("/me/tokens").then(function (list) { self.tok.list = list; }, function (err) { self.tok.error = errorText(err); });
    },

    createToken: function () {
      var self = this, tok = self.tok;
      tok.error = "";
      if (!tok.name.trim()) { tok.error = i18n.t("errors.required"); return; }
      var days = parseInt(tok.days, 10);
      tok.busy = true;
      api.post("/me/tokens", { name: tok.name.trim(), days: days > 0 ? days : null }).then(
        function (r) {
          tok.busy = false;
          tok.created = r.token; // shown once
          tok.copied = false;
          tok.name = "";
          tok.days = "";
          self.loadTokens();
        },
        function (err) { tok.busy = false; tok.error = errorText(err); }
      );
    },

    copyToken: function () {
      var tok = this.tok;
      var done = function () { tok.copied = true; };
      if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(tok.created).then(done, function () {});
      else { // plain http on the intranet: fall back to selecting the text
        var ta = document.createElement("textarea");
        ta.value = tok.created;
        document.body.appendChild(ta);
        ta.select();
        try { if (document.execCommand("copy")) done(); } catch (e) { /* user can copy by hand */ }
        document.body.removeChild(ta);
      }
    },

    revokeToken: function (k) {
      var self = this;
      confirmDialog({ message: i18n.t("profile.token_revoke_confirm", { name: k.name }), confirm: i18n.t("profile.token_revoke") }).then(function (ok) {
        if (!ok) return;
        self.tok.busy = true;
        api.del("/me/tokens/" + k.id).then(
          function () { self.tok.busy = false; Alpine.store("toast").show(i18n.t("profile.token_revoked")); return self.loadTokens(); },
          function (err) { self.tok.busy = false; self.tok.error = errorText(err); }
        );
      });
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("profilePage", profilePage); });

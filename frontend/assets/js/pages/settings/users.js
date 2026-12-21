// User management (administrators only): list, filters, add/edit dialog, reset password, activate, batch groups.
function adminUsersPage() {
  function emptyForm() {
    return {
      open: false, id: null, username: "", first_name: "", last_name: "", email: "", department: "", password: "",
      must_change_password: true, is_staff: false, group_ids: [], busy: false, general: [], errors: {}, copied: false,
    };
  }
  // Server errors -> {fieldErrors: {field: [text]}, general: [text]}
  function sortErrors(err, known) {
    var fields = {}, general = [];
    if (err.errors && err.errors.length) {
      err.errors.forEach(function (e) {
        var text = fieldErrorText(e);
        if (e.field && known.indexOf(e.field) >= 0) (fields[e.field] = fields[e.field] || []).push(text);
        else general.push(text);
      });
    } else general.push(errorText(err));
    return { fields: fields, general: general };
  }

  return {
    allowed: false,
    denied: false,
    loading: true,
    error: "",
    items: [],
    page: 1,
    pages: 1,
    count: 0,
    filters: { q: "", group: "", status: "all" },
    groups: [],
    modules: [],
    selected: {}, // user id -> true (kept across pages)
    form: emptyForm(),
    reset: { open: false, user: null, password: "", must_change_password: true, busy: false, done: false, general: [], errors: {}, copied: false },
    batch: { open: false, add: [], remove: [], busy: false, general: [] },
    _seq: 0,

    get me() { return Alpine.store("me").data; },
    get isSuperuser() { return !!(this.me && this.me.is_superuser); },
    get selectedCount() { return Object.keys(this.selected).length; },
    get allSelected() {
      var sel = this.selected;
      return this.items.length > 0 && this.items.every(function (u) { return sel[u.id]; });
    },
    get isStaffForm() { return this.form.is_staff; },
    // The highest level per module over the ticked groups: what the person will get.
    get preview() {
      var ids = this.form.group_ids, levels = {};
      this.groups.forEach(function (g) {
        if (ids.indexOf(g.id) < 0) return;
        Object.keys(g.levels).forEach(function (k) { levels[k] = Math.max(levels[k] || 0, g.levels[k]); });
      });
      return this.modules
        .filter(function (m) { return m.ready && levels[m.key] > 0; })
        .map(function (m) { return { key: m.key, name: moduleName(m), level: levels[m.key] }; });
    },

    init: function () {
      var self = this;
      var g = new URLSearchParams(location.search).get("group");
      if (g && /^\d+$/.test(g)) self.filters.group = g;
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (!me.is_staff) { self.denied = true; self.loading = false; return; }
        self.allowed = true;
        return Promise.all([self.loadGroups(), self.load()]);
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },

    loadGroups: function () {
      var self = this;
      return Promise.all([api.get("/admin/groups"), api.get("/admin/modules")]).then(
        function (r) { self.groups = r[0]; self.modules = r[1]; },
        function (err) { self.error = errorText(err); }
      );
    },

    load: function () {
      var self = this;
      var seq = ++self._seq;
      self.loading = true;
      self.error = "";
      return api.get("/admin/users", {
        q: self.filters.q.trim(), group_id: self.filters.group, status: self.filters.status, page: self.page, size: 25,
      }).then(
        function (r) {
          if (seq !== self._seq) return;
          self.items = r.items;
          self.page = r.page;
          self.pages = r.pages;
          self.count = r.count;
          self.loading = false;
        },
        function (err) { if (seq !== self._seq) return; self.loading = false; self.error = errorText(err); }
      );
    },
    apply: function () { this.page = 1; return this.load(); },
    go: function (page) { this.page = page; this.load(); window.scrollTo(0, 0); },
    refresh: function () { var self = this; return Promise.all([self.loadGroups(), self.load()]); },

    // ---- selection
    toggleOne: function (u, on) {
      var sel = Object.assign({}, this.selected);
      if (on) sel[u.id] = true; else delete sel[u.id];
      this.selected = sel;
    },
    toggleAll: function (on) {
      var sel = Object.assign({}, this.selected);
      this.items.forEach(function (u) { if (on) sel[u.id] = true; else delete sel[u.id]; });
      this.selected = sel;
    },

    // ---- helpers shared by the dialogs
    toggleGroup: function (form, id, on) {
      var ids = form.group_ids.filter(function (x) { return x !== id; });
      if (on) ids.push(id);
      form.group_ids = ids;
    },
    generate: function (target) { target.password = randomPassword(12); target.copied = false; },
    copy: function (text, target) {
      copyText(text).then(function (ok) {
        if (ok) target.copied = true;
        else Alpine.store("toast").show(i18n.t("um.copy_failed"), "error");
      });
    },
    toast: function (key, params) { Alpine.store("toast").show(i18n.t(key, params)); },

    // ---- add / edit
    openCreate: function () {
      this.form = Object.assign(emptyForm(), { open: true });
      this.$refs.userDlg.showModal();
    },
    openEdit: function (u) {
      this.form = Object.assign(emptyForm(), {
        open: true, id: u.id, username: u.username, first_name: u.first_name, last_name: u.last_name, email: u.email,
        department: u.department, must_change_password: u.must_change_password, is_staff: u.is_staff,
        group_ids: u.groups.map(function (g) { return g.id; }),
      });
      this.$refs.userDlg.showModal();
    },
    save: function () {
      var self = this, f = self.form;
      f.general = [];
      f.errors = {};
      var body = {
        first_name: f.first_name.trim(), last_name: f.last_name.trim(), email: f.email.trim(), department: f.department.trim(),
        group_ids: f.group_ids, must_change_password: f.must_change_password,
      };
      if (self.isSuperuser) body.is_staff = f.is_staff;
      var call;
      if (f.id) call = api.patch("/admin/users/" + f.id, body);
      else {
        if (!f.username.trim()) f.errors.username = [i18n.t("errors.required")];
        if (!f.password) f.errors.password = [i18n.t("errors.required")];
        if (Object.keys(f.errors).length) return;
        body.username = f.username.trim();
        body.password = f.password;
        call = api.post("/admin/users", body);
      }
      f.busy = true;
      call.then(
        function () {
          f.busy = false;
          var created = !f.id;
          self.$refs.userDlg.close();
          self.toast(created ? "um.toast.created" : "um.toast.updated");
          self.refresh();
        },
        function (err) {
          f.busy = false;
          var sorted = sortErrors(err, ["username", "first_name", "last_name", "email", "department", "password", "group_ids"]);
          f.errors = sorted.fields;
          f.general = sorted.general;
        }
      );
    },

    // ---- reset password
    openReset: function (u) {
      this.reset = { open: true, user: u, password: "", must_change_password: true, busy: false, done: false, general: [], errors: {}, copied: false };
      this.$refs.resetDlg.showModal();
    },
    submitReset: function () {
      var self = this, r = self.reset;
      r.general = [];
      r.errors = {};
      if (!r.password) { r.errors.password = [i18n.t("errors.required")]; return; }
      r.busy = true;
      api.post("/admin/users/" + r.user.id + "/reset-password", { password: r.password, must_change_password: r.must_change_password }).then(
        function () { r.busy = false; r.done = true; self.load(); }, // the password stays on screen once, for copying
        function (err) {
          r.busy = false;
          var sorted = sortErrors(err, ["password"]);
          r.errors = sorted.fields;
          r.general = sorted.general;
        }
      );
    },

    // ---- activate / deactivate
    deactivate: function (u) {
      var self = this;
      confirmDialog({
        title: i18n.t("um.deactivate.title"),
        message: i18n.t("um.deactivate.message", { name: u.username }),
        confirm: i18n.t("um.action.deactivate"),
      }).then(function (ok) {
        if (!ok) return;
        api.post("/admin/users/" + u.id + "/deactivate").then(
          function () { self.toast("um.toast.deactivated"); self.load(); },
          function (err) { Alpine.store("toast").show(errorText(err), "error"); self.load(); }
        );
      });
    },
    activate: function (u) {
      var self = this;
      api.post("/admin/users/" + u.id + "/activate").then(
        function () { self.toast("um.toast.activated"); self.load(); },
        function (err) { Alpine.store("toast").show(errorText(err), "error"); }
      );
    },

    // ---- batch groups
    openBatch: function () {
      if (!this.selectedCount) return;
      this.batch = { open: true, add: [], remove: [], busy: false, general: [] };
      this.$refs.batchDlg.showModal();
    },
    toggleBatch: function (side, id, on) {
      var other = side === "add" ? "remove" : "add";
      var list = this.batch[side].filter(function (x) { return x !== id; });
      if (on) {
        list.push(id);
        this.batch[other] = this.batch[other].filter(function (x) { return x !== id; }); // never both
      }
      this.batch[side] = list;
    },
    submitBatch: function () {
      var self = this, b = self.batch;
      b.general = [];
      b.busy = true;
      api.post("/admin/users/batch-groups", {
        user_ids: Object.keys(self.selected).map(Number), add_group_ids: b.add, remove_group_ids: b.remove,
      }).then(
        function (r) {
          b.busy = false;
          self.$refs.batchDlg.close();
          self.selected = {};
          self.toast("um.toast.batch_done", { n: r.updated });
          self.refresh();
        },
        function (err) { b.busy = false; b.general = sortErrors(err, []).general; }
      );
    },
  };
}

document.addEventListener("alpine:init", function () { Alpine.data("adminUsersPage", adminUsersPage); });

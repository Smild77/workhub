// Groups and access (administrators only): group x module matrix, new / rename / delete.
function adminGroupsPage() {
  function sameLevels(a, b) {
    return Object.keys(a).every(function (k) { return a[k] === b[k]; });
  }
  function toRow(g) {
    return Object.assign({}, g, { draft: Object.assign({}, g.levels), busy: false });
  }
  return {
    allowed: false,
    denied: false,
    loading: true,
    error: "",
    rows: [],
    allModules: [],
    form: { open: false, id: null, name: "", levels: {}, busy: false, general: [], errors: {} },

    // Only modules that exist as pages get a column (the others cannot be used yet).
    get modules() { return this.allModules.filter(function (m) { return m.ready; }); },

    init: function () {
      var self = this;
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (!me.is_staff) { self.denied = true; self.loading = false; return; }
        self.allowed = true;
        return self.load();
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },

    moduleLabel: function (m) { return moduleName(m); },

    load: function () {
      var self = this;
      self.loading = true;
      self.error = "";
      return Promise.all([api.get("/admin/groups"), api.get("/admin/modules")]).then(
        function (r) { self.rows = r[0].map(toRow); self.allModules = r[1]; self.loading = false; },
        function (err) { self.loading = false; self.error = errorText(err); }
      );
    },

    dirty: function (r) { return !sameLevels(r.draft, r.levels); },
    undo: function (r) { r.draft = Object.assign({}, r.levels); },
    replaceRow: function (g) {
      this.rows = this.rows.map(function (r) { return r.id === g.id ? toRow(g) : r; });
    },

    saveLevels: function (r) {
      var self = this;
      r.busy = true;
      api.patch("/admin/groups/" + r.id, { levels: r.draft }).then(
        function (g) { self.replaceRow(g); Alpine.store("toast").show(i18n.t("um.toast.group_saved", { name: g.name })); },
        function (err) { r.busy = false; Alpine.store("toast").show(errorText(err), "error"); }
      );
    },

    openCreate: function () {
      var levels = {};
      this.modules.forEach(function (m) { levels[m.key] = 0; });
      this.form = { open: true, id: null, name: "", levels: levels, busy: false, general: [], errors: {} };
      this.$refs.groupDlg.showModal();
    },
    openRename: function (r) {
      this.form = { open: true, id: r.id, name: r.name, levels: {}, busy: false, general: [], errors: {} };
      this.$refs.groupDlg.showModal();
    },
    submitForm: function () {
      var self = this, f = self.form;
      f.general = [];
      f.errors = {};
      if (!f.name.trim()) { f.errors.name = [i18n.t("errors.required")]; return; }
      f.busy = true;
      var call = f.id
        ? api.patch("/admin/groups/" + f.id, { name: f.name.trim() })
        : api.post("/admin/groups", { name: f.name.trim(), levels: f.levels });
      call.then(
        function (g) {
          f.busy = false;
          self.$refs.groupDlg.close();
          Alpine.store("toast").show(i18n.t(f.id ? "um.toast.group_renamed" : "um.toast.group_created", { name: g.name }));
          self.load();
        },
        function (err) {
          f.busy = false;
          if (err.errors && err.errors.length) {
            err.errors.forEach(function (e) {
              var text = fieldErrorText(e);
              if (e.field === "name") (f.errors.name = f.errors.name || []).push(text);
              else f.general.push(text);
            });
          } else f.general.push(errorText(err));
        }
      );
    },

    remove: function (r) {
      var self = this;
      confirmDialog({
        title: i18n.t("um.groups.delete_title"),
        message: i18n.t("um.groups.delete_message", { name: r.name }),
        confirm: i18n.t("um.groups.delete"),
      }).then(function (ok) {
        if (!ok) return;
        api.del("/admin/groups/" + r.id).then(
          function () { Alpine.store("toast").show(i18n.t("um.toast.group_deleted", { name: r.name })); self.load(); },
          function (err) { Alpine.store("toast").show(errorText(err), "error"); self.load(); }
        );
      });
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("adminGroupsPage", adminGroupsPage); });

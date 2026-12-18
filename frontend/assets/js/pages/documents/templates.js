// Templates (managers): every revision grouped by form code, and the upload of a new form or a new revision.
function documentsTemplatesPage() {
  var FIELDS = ["category_id", "code", "name", "file"];
  return {
    groups: [], // [{category, codes: [{code, latest, revs}]}]
    categories: [],
    form: { category_id: "", code: "", name: "", revOf: "" },
    errs: {},
    general: [],
    importErrors: [],
    error: "",
    ready: false,
    busy: false,

    init: function () {
      var self = this;
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (dc.level() < 3) { self.error = i18n.t("errors.forbidden"); return; }
        return self.load();
      }, function (err) { self.error = errorText(err); });
    },

    load: function () {
      var self = this;
      self.error = "";
      return Promise.all([api.get("/documents/templates", { all: 1 }), api.get("/documents/categories", { all: 1 })]).then(
        function (res) {
          self.groups = res[0].map(function (g) {
            var byCode = {};
            var codes = [];
            g.templates.forEach(function (t) {
              var c = byCode[t.code];
              if (!c) { c = byCode[t.code] = { code: t.code, latest: t, revs: [] }; codes.push(c); }
              c.revs.push(t);
            });
            return { category: g.category, codes: codes };
          });
          self.categories = res[1].filter(function (c) { return c.is_active; });
          self.ready = true;
        },
        function (err) { self.error = errorText(err); }
      );
    },

    detail: function (t) {
      var parts = [i18n.t("documents.templates.fields_n", { n: t.field_count })];
      if (t.activated_at) parts.push(i18n.t("documents.templates.activated", { date: fmt.date(t.activated_at) }));
      else parts.push(i18n.t("documents.templates.created", { date: fmt.date(t.created_at) }));
      return parts.join(" · ");
    },

    // A short name for an import problem code ("bad_name" -> "Bad field name")
    importCode: function (e) {
      var key = "documents.import_code." + e.code;
      return i18n.has(key) ? i18n.t(key) : "";
    },

    newRev: function (c, category) {
      this.form = { category_id: String(category.id), code: c.code, name: c.latest.name, revOf: c.code };
      this.resetErrors();
      var el = document.getElementById("upload");
      if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
    },
    newCode: function () { this.form = { category_id: this.form.category_id, code: "", name: "", revOf: "" }; this.resetErrors(); },
    resetErrors: function () { this.errs = {}; this.general = []; this.importErrors = []; },

    upload: function () {
      var self = this;
      if (self.busy) return;
      self.resetErrors();
      var file = self.$refs.file.files[0];
      if (!self.form.category_id) self.errs.category_id = i18n.t("errors.required");
      if (!file) self.errs.file = i18n.t("errors.required");
      if (Object.keys(self.errs).length) return;
      var body = new FormData();
      body.append("category_id", self.form.category_id);
      body.append("code", self.form.code.trim());
      body.append("name", self.form.name.trim());
      body.append("file", file);
      self.busy = true;
      api.upload("/documents/templates", body).then(
        function (t) {
          self.busy = false;
          location.href = "/documents/template.html?id=" + t.id + "&new=1";
        },
        function (err) {
          self.busy = false;
          if (err.code === "template_invalid") {
            self.importErrors = err.errors && err.errors.length ? err.errors : [{ code: "", message: err.message }];
            return;
          }
          var list = err.errors || [];
          if (!list.length) {
            if (FIELDS.indexOf(err.field) >= 0) self.errs[err.field] = errorText(err);
            else self.general = [errorText(err)];
            return;
          }
          list.forEach(function (e) {
            if (FIELDS.indexOf(e.field) >= 0) { if (!self.errs[e.field]) self.errs[e.field] = fieldErrorText(e); }
            else self.general.push(fieldErrorText(e));
          });
        }
      );
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("documentsTemplatesPage", documentsTemplatesPage); });

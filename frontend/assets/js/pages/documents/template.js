// One template (managers): labels / required / help / order, the amount field, test fill, activate / retire.
function documentsTemplatePage() {
  var SAMPLES = { text: "ข้อความตัวอย่าง", longtext: "บรรทัดที่ 1\nบรรทัดที่ 2", number: "12", money: "1250.50" };
  return {
    id: 0,
    tpl: null,
    fields: [], // editable copy of tpl.fields
    name: "",
    amountField: "",
    saved: "",
    errs: {},
    general: [],
    loading: true,
    error: "",
    notFound: false,
    busy: false,
    confirm: "",
    // test fill
    testOpen: false,
    values: {},
    testGeneral: [],
    today: dc.todayIso(),

    init: function () {
      var self = this;
      self.id = parseInt(dc.params().id, 10) || 0;
      window.addEventListener("beforeunload", function (e) { if (self.dirty) { e.preventDefault(); e.returnValue = ""; } });
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (dc.level() < 3) { self.loading = false; self.error = i18n.t("errors.forbidden"); return; }
        if (!self.id) { self.loading = false; self.notFound = true; return; }
        return self.load().then(function () {
          if (dc.params().new && self.tpl) {
            Alpine.store("toast").show(i18n.t("documents.tpl.toast_imported"));
            history.replaceState(null, "", location.pathname + "?id=" + self.id);
          }
        });
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },

    get isDraft() { return !!this.tpl && this.tpl.status === "draft"; },
    get blocks() { return dc.layout(this.fields); },
    get blockCount() { return this.blocks.length; },
    get amountChoices() { return this.fields.filter(function (f) { return f.type === "money" || f.type === "sum"; }); },
    get testFields() { return this.fields.filter(function (f) { return f.type !== "sum"; }); },
    get dirty() { return !!this.tpl && this.snapshot() !== this.saved; },

    // One screen row per field; the fields of a table (item_1, item_2, ...) are one row per column
    get rows() {
      var out = [];
      this.blocks.forEach(function (b, i) {
        if (b.type === "field") {
          out.push({ key: b.f.name, i: i, first: true, name: b.f.name, f: b.f, fields: [b.f], label: b.f.label === b.f.name ? "" : b.f.label, tableRows: 0 });
          return;
        }
        b.columns.forEach(function (c, k) {
          var fs = b.rows.map(function (r) { return r.cells[c.key]; }).filter(Boolean);
          out.push({ key: b.id + "." + c.key, i: i, first: k === 0, name: c.key + "_N", f: fs[0], fields: fs, label: fs[0].label === fs[0].name ? "" : fs[0].label, tableRows: b.rows.length });
        });
      });
      return out;
    },

    snapshot: function () {
      return JSON.stringify([this.name, this.amountField, this.fields.map(function (f) { return [f.name, f.label, f.required, f.help, f.order]; })]);
    },

    load: function () {
      var self = this;
      self.loading = true;
      self.error = "";
      self.notFound = false;
      return api.get("/documents/templates/" + self.id).then(
        function (t) { self.loading = false; self.render(t); },
        function (err) {
          self.loading = false;
          self.tpl = null;
          if (err.status === 404) self.notFound = true;
          else self.error = errorText(err);
        }
      );
    },

    render: function (t) {
      this.tpl = t;
      document.title = t.code + " " + t.name;
      this.fields = JSON.parse(JSON.stringify(t.fields));
      this.name = t.name;
      this.amountField = t.amount_field || "";
      this.errs = {};
      this.general = [];
      this.confirm = "";
      this.saved = this.snapshot();
      // sample values for the test form (the same idea as the server's sample_value)
      var vals = {};
      var today = dc.todayIso();
      t.fields.forEach(function (f) {
        if (f.type === "sum") return;
        vals[f.name] = f.type === "check" ? true : f.type === "date" ? today : f.type === "select" ? (f.options[0] || "") : SAMPLES[f.type] || "";
      });
      this.values = vals;
    },

    // Change label / required / help of every field behind a screen row
    setProp: function (row, prop, value) {
      row.fields.forEach(function (f) { f[prop] = value; });
    },

    // Move a block (one field or one whole table) up or down; the orders are numbered again
    move: function (i, d) {
      var blocks = dc.layout(this.fields);
      var j = i + d;
      if (j < 0 || j >= blocks.length) return;
      var moved = blocks.splice(i, 1)[0];
      blocks.splice(j, 0, moved);
      var byName = {};
      this.fields.forEach(function (f) { byName[f.name] = f; });
      var n = 0;
      blocks.forEach(function (b) {
        var names = b.type === "field" ? [b.f.name] : [].concat.apply([], b.rows.map(function (r) { return b.columns.map(function (c) { return r.cells[c.key] ? r.cells[c.key].name : null; }); })).filter(Boolean);
        if (b.type === "table") names.sort(function (a, c) { return byName[a].order - byName[c].order; });
        names.forEach(function (nm) { byName[nm].order = n++; });
      });
    },

    save: function () {
      var self = this;
      if (self.busy || !self.dirty) return;
      self.errs = {};
      self.general = [];
      var body = { name: self.name.trim() };
      if (self.isDraft) {
        body.amount_field = self.amountField;
        body.fields = self.fields.map(function (f) { return { name: f.name, label: (f.label || "").trim(), required: !!f.required, help: (f.help || "").trim(), order: f.order }; });
      }
      self.busy = true;
      return api.patch("/documents/templates/" + self.id, body).then(
        function (t) {
          self.busy = false;
          self.render(t);
          Alpine.store("toast").show(i18n.t("documents.tpl.toast_saved"));
        },
        function (err) { self.busy = false; self.failed(err); return Promise.reject(err); }
      ).catch(function () {});
    },

    failed: function (err) {
      var self = this;
      if (err.status === 404) { self.tpl = null; self.notFound = true; return; }
      if (err.status === 409) { Alpine.store("toast").show(i18n.t("documents.tpl.status_changed"), "error"); self.load(); return; }
      var r = dc.formErrors(err);
      Object.keys(r.fields).forEach(function (k) { self.errs[k] = r.fields[k]; });
      self.general = r.general.concat(Object.keys(r.fields).filter(function (k) { return k !== "name" && k !== "amount_field"; }).map(function (k) { return k + ": " + r.fields[k]; }));
    },

    // Retiring asks in the shared dialog; activating keeps its in-page panel (it shows the unsaved warning).
    retire: function () {
      var self = this;
      if (self.busy) return;
      confirmDialog({ title: i18n.t("documents.tpl.confirm_retire"), message: i18n.t("documents.tpl.retire_help"), confirm: i18n.t("documents.tpl.retire_yes") }).then(function (ok) {
        if (ok) self.act("retire");
      });
    },

    act: function (what) {
      var self = this;
      if (self.busy) return;
      self.busy = true;
      api.post("/documents/templates/" + self.id + "/" + what).then(
        function (t) {
          self.busy = false;
          self.render(t);
          Alpine.store("toast").show(i18n.t(what === "activate" ? "documents.tpl.toast_activated" : "documents.tpl.toast_retired"));
        },
        function (err) { self.busy = false; self.confirm = ""; self.failed(err); }
      );
    },

    downloadSource: function () {
      var self = this;
      self.busy = true;
      api.download("/documents/templates/" + self.id + "/source").then(
        function (res) { self.busy = false; dc.saveFile(res, self.tpl.code + "." + self.tpl.kind); },
        function (err) { self.busy = false; Alpine.store("toast").show(errorText(err), "error"); }
      );
    },

    // ---- test fill ----
    openTest: function () { this.testOpen = true; },
    tidy: function (fld) {
      var v = (this.values[fld.name] || "").trim();
      if (v === "") { this.values[fld.name] = ""; return; }
      if (!dc.isNumber(v)) { this.errs[fld.name] = i18n.t("errors.invalid_number"); return; }
      var e = Object.assign({}, this.errs); delete e[fld.name]; this.errs = e;
      if (fld.type === "money") this.values[fld.name] = dc.money(v).replace(/,/g, "");
    },
    runTest: function () {
      var self = this;
      if (self.busy) return;
      self.errs = {};
      self.testGeneral = [];
      var values = {};
      self.testFields.forEach(function (f) { values[f.name] = f.type === "check" ? !!self.values[f.name] : (self.values[f.name] || "").toString().trim(); });
      self.busy = true;
      api.download("/documents/templates/" + self.id + "/test", { values: values }).then(
        function (res) { self.busy = false; dc.saveFile(res, self.tpl.code + "-test." + self.tpl.kind); },
        function (err) {
          self.busy = false;
          var list = err.errors || [];
          list.forEach(function (e) {
            var field = e.field ? String(e.field).replace(/^values\./, "") : "";
            if (field && values.hasOwnProperty(field)) self.errs[field] = fieldErrorText(e);
            else self.testGeneral.push(fieldErrorText(e));
          });
          if (!list.length) self.testGeneral.push(errorText(err));
        }
      );
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("documentsTemplatePage", documentsTemplatePage); });

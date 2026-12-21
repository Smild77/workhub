// Fill a form: new (?template=ID) or edit a draft / a document sent back (?no=NUMBER).
// The inputs are built from the template's fields; sums and the baht text are worked out live.
function documentsFillPage() {
  return {
    templateId: 0,
    no: "",
    tpl: null,
    category: null,
    catInfo: null,
    doc: null, // the saved document when editing
    f: { title: "", doc_date: "", department: "" },
    values: {},
    note: "",
    errs: {},
    general: [],
    changesNote: "",
    loading: true,
    ready: false,
    notFound: false,
    locked: false,
    loadError: "",
    busy: "", // "" | "draft" | "send"
    leaving: false,
    saved: "", // JSON of what was last saved / loaded, to know about unsaved changes
    today: dc.todayIso(),
    draft: null,
    restored: false,
    draftSaved: false,

    init: function () {
      var self = this;
      var p = dc.params();
      self.templateId = parseInt(p.template, 10) || 0;
      self.no = p.no || "";
      // Leaving with unsaved changes: the browser asks first.
      window.addEventListener("beforeunload", function (e) {
        if (self.dirty && !self.leaving) { e.preventDefault(); e.returnValue = ""; }
      });
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (dc.level() < 2) { self.loading = false; self.loadError = i18n.t("errors.forbidden"); return; }
        if (!self.no && !self.templateId) { self.loading = false; self.notFound = true; return; }
        return self.load();
      }, function (err) { self.loading = false; self.loadError = errorText(err); });
    },

    get me() { return Alpine.store("me").data; },
    get blocks() { return this.tpl ? dc.layout(this.tpl.fields) : []; },
    get sums() { return this.tpl ? dc.computeSums(this.tpl.fields, this.values) : {}; },
    get needsReview() { return !!(this.catInfo && this.catInfo.needs_review); },
    get dirty() { return this.ready && this.snapshot() !== this.saved; },
    get sendHint() {
      if (!this.catInfo) return "";
      return this.needsReview
        ? i18n.t("documents.fill.send_via", { route: this.catInfo.review_route_name })
        : i18n.t("documents.fill.send_no_review");
    },

    snapshot: function () { return JSON.stringify([this.f, this.values]); },

    load: function () {
      var self = this;
      self.loading = true;
      self.loadError = "";
      self.notFound = false;
      self.locked = false;
      var first = self.no
        ? api.get("/documents/documents/" + encodeURIComponent(self.no))
        : api.get("/documents/templates/" + self.templateId);
      return Promise.all([first, api.get("/documents/categories")]).then(
        function (res) {
          var cats = res[1];
          var d = self.no ? res[0] : null;
          self.doc = d;
          self.tpl = d ? d.template : res[0];
          self.category = d ? d.category : res[0].category;
          self.catInfo = cats.filter(function (c) { return c.id === self.category.id; })[0] || null;
          self.loading = false;
          if (d && d.actions.indexOf("edit") < 0) { self.locked = true; return; }
          if (!d && self.tpl.status !== "active") { self.notFound = true; return; }
          self.fill(d);
          self.ready = true;
          self.startDraft();
        },
        function (err) {
          self.loading = false;
          if (err.status === 404) self.notFound = true;
          else self.loadError = errorText(err);
        }
      );
    },

    // Put a document (or the empty form) into the inputs
    fill: function (d) {
      var self = this;
      var vals = {};
      self.tpl.fields.forEach(function (fld) {
        if (fld.type === "sum") return;
        var v = d && d.data ? d.data[fld.name] : undefined;
        vals[fld.name] = fld.type === "check" ? !!v : (v === undefined || v === null ? "" : String(v));
      });
      self.values = vals;
      self.f = {
        title: d ? d.title : "",
        doc_date: d ? d.doc_date : dc.todayIso(),
        department: d ? d.department : (self.me && self.me.department) || "",
      };
      self.note = "";
      self.errs = {};
      self.general = [];
      self.changesNote = "";
      if (d && d.status === "changes") {
        var asked = d.events.filter(function (e) { return e.code === "review_changes"; }).pop();
        self.changesNote = asked ? asked.note : "";
      }
      self.saved = self.snapshot();
    },

    // Unsent input is kept on this device (key per template / document) and offered again after a reload.
    startDraft: function () {
      var self = this;
      if (self.draft) return;
      self.draft = formDraft("wh-draft:documents:" + (self.no ? "doc:" + self.no : "tpl:" + self.templateId));
      var old = self.draft.read();
      if (old && old.f && old.values && JSON.stringify([old.f, old.values]) !== self.saved) {
        self.f = Object.assign(self.f, old.f);
        self.values = Object.assign(self.values, old.values);
        self.note = old.note || "";
        self.restored = true;
      }
      self.$watch(function () { return self.snapshot() + "|" + self.note; }, function () {
        self.draftSaved = false;
        if (!self.dirty) { self.draft.clear(); return; }
        self.draft.schedule({ f: self.f, values: self.values, note: self.note }, function () { self.draftSaved = true; });
      });
    },
    discardDraft: function () {
      this.draft.clear();
      this.restored = false;
      this.draftSaved = false;
      this.fill(this.doc);
    },

    // A number is tidied when the person leaves the input; a money amount gets its 2 decimals.
    tidy: function (fld) {
      var v = (this.values[fld.name] || "").trim();
      if (v === "") { this.values[fld.name] = ""; this.clearErr(fld.name); return; }
      if (!dc.isNumber(v)) { this.errs[fld.name] = i18n.t("errors.invalid_number"); return; }
      this.clearErr(fld.name);
      if (fld.type === "money") this.values[fld.name] = dc.money(v).replace(/,/g, "");
    },
    clearErr: function (name) { var e = Object.assign({}, this.errs); delete e[name]; this.errs = e; },

    payload: function () {
      var data = {};
      var self = this;
      self.tpl.fields.forEach(function (fld) {
        if (fld.type === "sum") return;
        var v = self.values[fld.name];
        data[fld.name] = fld.type === "check" ? !!v : (v || "").toString().trim();
      });
      return { title: self.f.title.trim(), doc_date: self.f.doc_date, department: self.f.department.trim(), data: data };
    },

    // Save the draft; with send = true also send it (a review route, or done at once when the category has none).
    save: function (send) {
      var self = this;
      if (self.busy) return;
      self.errs = {};
      self.general = [];
      self.busy = send ? "send" : "draft";
      var body = self.payload();
      var saving = self.doc
        ? api.patch("/documents/documents/" + encodeURIComponent(self.doc.number), Object.assign({ updated_at: self.doc.updated_at }, body))
        : api.post("/documents/documents", Object.assign({ template_id: self.tpl.id }, body));
      saving.then(function (d) {
        // From here on this is an editing session of a saved draft (so a failed send never saves twice).
        self.doc = d;
        self.no = d.number;
        self.saved = self.snapshot();
        if (self.draft) self.draft.clear();
        history.replaceState(null, "", location.pathname + "?no=" + encodeURIComponent(d.number));
        if (!send) return d;
        return api.post("/documents/documents/" + encodeURIComponent(d.number) + "/submit", { updated_at: d.updated_at, note: self.note.trim() });
      }).then(
        function (d) {
          self.busy = "";
          self.leaving = true;
          location.href = "/documents/doc.html?no=" + encodeURIComponent(d.number) + "&done=" + (send ? "sent" : "saved");
        },
        function (err) { self.failed(err); }
      );
    },

    failed: function (err) {
      var self = this;
      self.busy = "";
      if (err.status === 409) {
        Alpine.store("toast").show(i18n.t("documents.status_changed"), "error");
        if (self.doc) { self.no = self.doc.number; self.ready = false; self.load(); }
        return;
      }
      if (err.status === 404) { self.ready = false; self.notFound = true; return; }
      var r = dc.formErrors(err);
      self.errs = r.fields;
      self.general = r.general;
      if (!Object.keys(r.fields).length && !r.general.length) Alpine.store("toast").show(errorText(err), "error");
      self.$nextTick(function () {
        var first = document.querySelector(".has-error, .form-errors");
        if (first && first.scrollIntoView) first.scrollIntoView({ block: "center", behavior: "smooth" });
      });
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("documentsFillPage", documentsFillPage); });

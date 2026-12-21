// One document: values, linked review, download, and the actions the API allows (edit / send / cancel / delete).
function documentsDocPage() {
  return {
    no: "",
    d: null,
    cat: null,
    loading: true,
    error: "",
    notFound: false,
    busy: false,
    confirm: "", // "send" | "cancel" | "delete"
    note: "",

    init: function () {
      var self = this;
      var p = dc.params();
      self.no = p.no || "";
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (!self.no) { self.loading = false; self.notFound = true; return; }
        return self.load().then(function () {
          if (p.done && self.d) {
            var key = p.done === "sent" ? (self.d.status === "done" ? "documents.toast.done" : "documents.toast.sent") : "documents.toast.saved";
            Alpine.store("toast").show(i18n.t(key));
            history.replaceState(null, "", location.pathname + "?no=" + encodeURIComponent(self.no));
          }
        });
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },

    url: function () { return "/documents/documents/" + encodeURIComponent(this.no); },

    load: function () {
      var self = this;
      self.loading = true;
      self.error = "";
      self.notFound = false;
      return api.get(self.url()).then(
        function (d) { self.loading = false; self.render(d); self.loadCategory(d); },
        function (err) {
          self.loading = false;
          self.d = null;
          if (err.status === 404) self.notFound = true;
          else self.error = errorText(err);
        }
      );
    },

    render: function (d) {
      this.d = d;
      document.title = d.number + " " + d.title;
      this.confirm = "";
      this.note = "";
    },

    // To tell people whether sending starts a review
    loadCategory: function (d) {
      var self = this;
      if (self.cat && self.cat.id === d.category.id) return;
      api.get("/documents/categories", { all: dc.level() >= 3 ? 1 : 0 }).then(function (list) {
        self.cat = list.filter(function (c) { return c.id === d.category.id; })[0] || null;
      }, function () {});
    },

    can: function (a) { return !!this.d && this.d.actions.indexOf(a) >= 0; },
    get needsReview() { return !!(this.cat && this.cat.needs_review); },
    get routeName() { return this.cat ? this.cat.review_route_name : ""; },
    get blocks() { return this.d ? dc.layout(this.d.template.fields) : []; },
    get sums() { return this.d ? dc.computeSums(this.d.template.fields, this.d.data) : {}; },
    // Why it was sent back: the note of the last "sent back" event
    get changesNote() {
      if (!this.d) return "";
      var e = this.d.events.filter(function (x) { return x.code === "review_changes"; }).pop();
      return e ? e.note : "";
    },

    shown: function (f) {
      var v = f.type === "sum" ? this.sums[f.name] : this.d.data[f.name];
      return dc.showValue(f, v);
    },
    // Rows of a table that have something in them (all rows when all are empty: show one)
    shownRows: function (b) {
      var self = this;
      var used = b.rows.filter(function (r) {
        return b.columns.some(function (c) { var f = r.cells[c.key]; return f && self.shown(f) !== "" && f.type !== "check"; })
          || b.columns.some(function (c) { var f = r.cells[c.key]; return f && f.type === "check" && self.d.data[f.name]; });
      });
      return used.length ? used : b.rows.slice(0, 1);
    },

    download: function () {
      var self = this;
      self.busy = true;
      dc.downloadDocument(self.d.number).then(function (ok) {
        self.busy = false;
        if (ok) self.load(); // the download is on the history
      });
    },

    // The status changed under us (somebody else acted first): say so and reload.
    failed: function (err) {
      var self = this;
      self.busy = false;
      if (err.status === 409) {
        Alpine.store("toast").show(i18n.t("documents.status_changed"), "error");
        self.load();
        return;
      }
      if (err.status === 404) { self.d = null; self.notFound = true; return; }
      var r = dc.formErrors(err);
      Alpine.store("toast").show(r.general.length ? r.general.join(" ") : (Object.keys(r.fields).map(function (k) { return r.fields[k]; })[0] || errorText(err)), "error");
    },

    send: function () {
      var self = this;
      if (self.busy) return;
      self.busy = true;
      api.post(self.url() + "/submit", { updated_at: self.d.updated_at, note: self.note.trim() }).then(
        function (d) {
          self.busy = false;
          self.render(d);
          Alpine.store("toast").show(i18n.t(d.status === "done" ? "documents.toast.done" : "documents.toast.sent"));
          Alpine.store("bell").refresh();
        },
        function (err) { self.failed(err); }
      );
    },

    cancel: function () {
      var self = this;
      if (self.busy) return;
      confirmDialog({ title: i18n.t("documents.doc.confirm_cancel"), message: i18n.t("documents.doc.cancel_help"), confirm: i18n.t("documents.doc.cancel_yes"), cancel: i18n.t("documents.doc.cancel_no") }).then(function (ok) {
        if (!ok) return;
        self.busy = true;
        api.post(self.url() + "/cancel", { note: self.note.trim() }).then(
          function (d) {
            self.busy = false;
            self.confirm = "";
            self.render(d);
            Alpine.store("toast").show(i18n.t("documents.toast.cancelled"));
          },
          function (err) { self.failed(err); }
        );
      });
    },

    // Delete a draft: asks in a dialog, then goes to the list with a toast there.
    remove: function () {
      var self = this;
      if (self.busy) return;
      confirmDialog({ title: i18n.t("documents.doc.confirm_delete"), message: i18n.t("documents.doc.delete_help"), confirm: i18n.t("documents.doc.delete_yes") }).then(function (ok) {
        if (!ok) return;
        self.busy = true;
        api.del(self.url()).then(
          function () { storage.set("wh-flash", "documents.toast.deleted"); location.href = "/documents/"; },
          function (err) { self.failed(err); }
        );
      });
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("documentsDocPage", documentsDocPage); });

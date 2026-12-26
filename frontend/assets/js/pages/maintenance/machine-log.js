// The record sheet of one machine: the paper form as a table, printable on A4 landscape.
function maintMachineLogPage() {
  return {
    code: "",
    year: "",
    saved: "",
    d: null,
    loading: true,
    busy: false,
    error: "",
    canHeading: false,
    head: null, // the open heading form
    headErrors: { fields: {}, general: [] },
    printedAt: new Date(),

    init: function () {
      var self = this;
      var p = mx.params();
      self.code = p.code || "";
      self.year = /^\d{4}$/.test(p.year || "") ? p.year : "";
      self.saved = p.saved || "";
      self.error = "";
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        api.get("/maintenance/logs/options").then(
          function (o) { self.canHeading = o.can_edit_heading; },
          function () { /* the button is optional */ }
        );
        return self.load().then(function () { if (self.saved && self.d) self.showSaved(); });
      }).catch(function (err) { self.loading = false; self.error = errorText(err); });
    },

    url: function () {
      return location.pathname + "?code=" + encodeURIComponent(this.code) + (this.year ? "&year=" + this.year : "");
    },

    load: function () {
      var self = this, year = self.year;
      self.loading = true;
      return api.get("/maintenance/machines/" + encodeURIComponent(self.code) + "/log", { year: year }).then(
        function (d) {
          if (year !== self.year) return;
          self.d = d;
          self.loading = false;
          self.error = "";
          document.title = i18n.t("maintenance.sheet.title") + " " + d.machine.code;
        },
        function (err) { self.loading = false; self.d = null; self.error = errorText(err); }
      );
    },

    // The year in the address is kept even when it has no entries (any more).
    get years() {
      var list = this.d ? this.d.years.slice() : [];
      if (this.year && list.indexOf(Number(this.year)) < 0) list.push(Number(this.year));
      return list.sort(function (a, b) { return b - a; });
    },
    yearText: function (y) { return Alpine.store("i18n").lang === "th" ? y + 543 : y; },
    pickYear: function (year) {
      this.year = year;
      history.replaceState(null, "", this.url());
      this.load();
    },

    checkedDate: function (r) { return r.checked_at ? mx.sheetDate(mx.today(new Date(r.checked_at))) : ""; },

    showSaved: function () {
      var self = this;
      Alpine.store("toast").show(i18n.t("maintenance.toast.logged"));
      history.replaceState(null, "", self.url());
      self.$nextTick(function () {
        var row = self.$root.querySelector('tr[data-no="' + CSS.escape(self.saved) + '"]');
        if (row) row.scrollIntoView({ block: "center" });
      });
    },

    check: function (r) {
      var self = this;
      if (self.busy) return;
      var lines = [
        r.title,
        i18n.t("maintenance.sheet.worker") + ": " + r.worker,
        i18n.t("maintenance.sheet.cost") + ": " + (mx.money(r.cost) || "-"),
        i18n.t("maintenance.sheet.check_note"),
      ];
      confirmDialog({ title: i18n.t("maintenance.sheet.check_confirm"), message: lines.join("\n"), confirm: i18n.t("maintenance.action_log.verify"), danger: false }).then(function (ok) {
        if (!ok) return;
        self.busy = true;
        // A log is signed as it is on screen: the server refuses if it was edited in between.
        var body = r.is_log ? { updated_at: r.updated_at } : {};
        api.post("/maintenance/tickets/" + encodeURIComponent(r.number) + "/actions/verify", body).then(
          function () {
            return self.load().then(function () {
              self.busy = false;
              Alpine.store("toast").show(i18n.t("maintenance.toast.verify"));
              Alpine.store("bell").refresh();
            });
          },
          function (err) {
            self.busy = false;
            Alpine.store("toast").show(err.code !== "entry_changed" && err.status === 409 ? i18n.t("maintenance.status_changed") : errorText(err), "error");
            self.load();
          }
        );
      });
    },

    editHeading: function () {
      this.headErrors = { fields: {}, general: [] };
      this.head = this.head ? null : { title: this.d.heading.title, form_no: this.d.heading.form_no };
    },
    saveHeading: function () {
      var self = this;
      if (self.busy) return;
      self.busy = true;
      self.headErrors = { fields: {}, general: [] };
      api.put("/maintenance/logs/heading", { title: self.head.title, form_no: self.head.form_no }).then(
        function (h) {
          self.busy = false;
          self.d.heading = h;
          self.head = null;
          Alpine.store("toast").show(i18n.t("maintenance.sheet.heading_saved"));
        },
        function (err) { self.busy = false; self.headErrors = mx.formErrors(err, ["title", "form_no"]); }
      );
    },

    stamp: function () { this.printedAt = new Date(); },
    print: function () {
      this.stamp();
      this.$nextTick(function () { window.print(); });
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("maintMachineLogPage", maintMachineLogPage); });

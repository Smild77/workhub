// Document list: KPIs, filters kept in the URL, rows grouped by day (newest day first).
function documentsIndexPage() {
  var RANGES = ["all", "today", "week", "month", "custom"];
  return {
    ranges: RANGES,
    statuses: dc.STATUSES,
    scope: "mine",
    range: "all",
    from: "",
    to: "",
    category: "",
    template: "",
    status: "",
    q: "",
    page: 1,
    rows: [],
    pages: 1,
    loading: true,
    error: "",
    dash: null,
    categories: [],
    templates: [],
    downloading: "",
    today: dc.todayIso(),
    _seq: 0,

    init: function () {
      var self = this;
      self.readUrl();
      window.addEventListener("popstate", function () { self.readUrl(); self.load(); });
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (dc.level() < 1) { self.loading = false; self.error = i18n.t("errors.forbidden"); return; }
        self.loadDash();
        self.load();
        api.get("/documents/categories").then(function (list) { self.categories = list; }, function () {});
        api.get("/documents/templates", { all: dc.level() >= 3 ? 1 : 0 }).then(function (groups) {
          var seen = {};
          groups.forEach(function (g) {
            g.templates.forEach(function (t) { if (!seen[t.code]) { seen[t.code] = 1; self.templates.push({ code: t.code, name: t.name }); } });
          });
        }, function () {});
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },

    get canCreate() { return dc.level() >= 2; },
    get filtered() { return !!(this.status || this.category || this.template || this.q.trim() || this.range !== "all"); },

    // Rows of the page grouped by their document date (the list is sorted newest date first)
    get groups() {
      var out = [];
      this.rows.forEach(function (it) {
        var last = out[out.length - 1];
        if (!last || last.date !== it.doc_date) { last = { date: it.doc_date, items: [] }; out.push(last); }
        last.items.push(it);
      });
      return out;
    },

    readUrl: function () {
      var p = dc.params();
      this.scope = p.scope === "all" ? "all" : "mine";
      this.range = RANGES.indexOf(p.range) >= 0 ? p.range : (p.from || p.to ? "custom" : "all");
      this.from = /^\d{4}-\d{2}-\d{2}$/.test(p.from || "") ? p.from : "";
      this.to = /^\d{4}-\d{2}-\d{2}$/.test(p.to || "") ? p.to : "";
      this.category = p.category || "";
      this.template = p.template || "";
      this.status = dc.STATUSES.indexOf(p.status) >= 0 ? p.status : "";
      this.q = p.q || "";
      this.page = parseInt(p.page, 10) > 0 ? parseInt(p.page, 10) : 1;
    },
    writeUrl: function () {
      var parts = [];
      var add = function (k, v) { if (v !== "" && v !== null && v !== undefined) parts.push(k + "=" + encodeURIComponent(v)); };
      add("scope", this.scope !== "mine" ? this.scope : "");
      add("range", this.range !== "all" ? this.range : "");
      if (this.range === "custom") { add("from", this.from); add("to", this.to); }
      add("category", this.category);
      add("template", this.template);
      add("status", this.status);
      add("q", this.q.trim());
      add("page", this.page > 1 ? this.page : "");
      history.replaceState(null, "", location.pathname + (parts.length ? "?" + parts.join("&") : ""));
    },

    // The dates a quick range stands for (today is the factory's date)
    dates: function () {
      var today = dc.todayIso();
      switch (this.range) {
        case "today": return { from: today, to: today };
        case "week": return { from: dc.weekStart(today), to: today };
        case "month": return { from: dc.monthStart(today), to: today };
        case "custom": return { from: this.from, to: this.to };
      }
      return { from: "", to: "" };
    },

    reload: function () { this.loadDash(); return this.load(); },

    loadDash: function () {
      var self = this;
      return api.get("/documents/dashboard").then(function (d) { self.dash = d; }, function (err) { self.error = errorText(err); });
    },

    load: function () {
      var self = this;
      var seq = ++self._seq;
      var d = self.dates();
      self.loading = true;
      self.error = "";
      return api.get("/documents/documents", {
        scope: self.scope, date_from: d.from, date_to: d.to, category: self.category, template: self.template,
        status: self.status, q: self.q.trim(), page: self.page, size: 25,
      }).then(
        function (r) {
          if (seq !== self._seq) return;
          self.rows = r.items;
          self.pages = r.pages;
          self.page = r.page;
          self.loading = false;
          self.writeUrl();
        },
        function (err) { if (seq !== self._seq) return; self.loading = false; self.rows = []; self.error = errorText(err); }
      );
    },

    apply: function () { this.page = 1; this.writeUrl(); return this.load(); },
    setScope: function (s) { this.scope = s; return this.apply(); },
    setRange: function (r) {
      if (r === "custom" && !this.from && !this.to) { this.from = dc.monthStart(dc.todayIso()); this.to = dc.todayIso(); }
      this.range = r;
      return this.apply();
    },
    // KPI links start a new search
    quick: function (o) {
      this.scope = o.scope;
      this.status = o.status || "";
      this.range = o.range || "all";
      this.category = "";
      this.template = "";
      this.q = "";
      return this.apply();
    },
    go: function (page) {
      this.page = page;
      this.writeUrl();
      this.load();
      window.scrollTo(0, 0);
    },

    download: function (it) {
      var self = this;
      self.downloading = it.number;
      dc.downloadDocument(it.number).then(function () { self.downloading = ""; });
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("documentsIndexPage", documentsIndexPage); });

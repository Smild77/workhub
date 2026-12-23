// Maintenance overview: KPIs, filters, ticket list, workload. State lives in the URL query.
function maintIndexPage() {
  var TABS = ["active", "new", "working", "done", "overdue", "closed", "all"];
  return {
    tabs: TABS,
    tab: "active", // "open" (link from My work) is valid too, no tab is highlighted then
    q: "",
    machine: "",
    assignee: "",
    priority: "",
    mine: false,
    page: 1,
    rows: [],
    pages: 1,
    loading: true,
    error: "",
    dash: null,
    machines: [],
    people: [],
    sel: "", // the repair opened in the side panel (wide screens only)
    _seq: 0,

    init: function () {
      var self = this;
      self.readUrl();
      window.addEventListener("popstate", function () { self.readUrl(); self.load(); });
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        self.reload();
        mx.allMachines(true).then(function (list) { self.machines = list; }, function () {});
        api.get("/maintenance/people").then(function (list) { self.people = list; }, function () {});
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },

    get canReport() { return mx.level() >= 2; },
    get maxOpen() {
      return this.dash ? Math.max.apply(null, [1].concat(this.dash.workload.map(function (w) { return w.open; }))) : 1;
    },
    get avgText() {
      var h = this.dash && this.dash.kpi.avg_repair_hours;
      if (h === null || h === undefined) return "-";
      if (h < 1) return i18n.t("maintenance.kpi.minutes", { n: Math.max(1, Math.round(h * 60)) });
      if (h < 48) return i18n.t("maintenance.kpi.hours", { n: Math.round(h * 10) / 10 });
      return i18n.t("maintenance.kpi.days_n", { n: Math.round(h / 2.4) / 10 });
    },

    readUrl: function () {
      var p = mx.params();
      this.tab = p.tab || "active";
      this.q = p.q || "";
      this.machine = p.machine || "";
      this.assignee = p.assignee || "";
      this.priority = p.priority || "";
      this.mine = p.mine === "1";
      this.page = parseInt(p.page, 10) > 0 ? parseInt(p.page, 10) : 1;
    },
    writeUrl: function () {
      var parts = [];
      var add = function (k, v) { if (v !== "" && v !== null && v !== undefined) parts.push(k + "=" + encodeURIComponent(v)); };
      add("tab", this.tab !== "active" ? this.tab : "");
      add("q", this.q.trim());
      add("machine", this.machine);
      add("assignee", this.assignee);
      add("priority", this.priority);
      add("mine", this.mine ? 1 : "");
      add("page", this.page > 1 ? this.page : "");
      history.replaceState(null, "", location.pathname + (parts.length ? "?" + parts.join("&") : ""));
    },

    reload: function () { this.loadDash(); return this.load(); },

    loadDash: function () {
      var self = this;
      return api.get("/maintenance/dashboard").then(function (d) { self.dash = d; }, function (err) { self.error = errorText(err); });
    },

    load: function () {
      var self = this;
      var seq = ++self._seq;
      self.loading = true;
      self.error = "";
      return api.get("/maintenance/tickets", {
        tab: self.tab, q: self.q.trim(), machine: self.machine, assignee: self.assignee,
        priority: self.priority, mine: self.mine ? 1 : "", page: self.page, size: 25,
      }).then(
        function (r) {
          if (seq !== self._seq) return;
          self.rows = r.items;
          self.sel = whPanel.keep(self.sel, r.items);
          self.pages = r.pages;
          self.page = r.page;
          self.loading = false;
          self.writeUrl();
        },
        function (err) { if (seq !== self._seq) return; self.loading = false; self.error = errorText(err); }
      );
    },

    open: function (e) { if (whPanel.take(e.click)) this.sel = e.no; },
    closePanel: function () { this.sel = ""; whPanel.closed(); },

    // A filter changed: back to page 1.
    apply: function () { this.page = 1; this.writeUrl(); return this.load(); },
    setTab: function (t) { this.tab = t; return this.apply(); },
    filterAssignee: function (id) { this.assignee = String(id); this.tab = "open"; return this.apply(); },
    go: function (page) {
      this.page = page;
      this.writeUrl();
      this.load();
      window.scrollTo(0, 0);
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("maintIndexPage", maintIndexPage); });

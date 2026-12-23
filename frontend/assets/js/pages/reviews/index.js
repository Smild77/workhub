// Review overview: KPIs, list by box (to me / mine / involved / all), filters kept in the URL, stuck list for managers.
function reviewIndexPage() {
  var STATUSES = ["in_review", "changes", "approved", "rejected", "cancelled"];
  return {
    statuses: STATUSES,
    box: "to_me",
    status: "",
    route: "",
    overdue: false,
    q: "",
    page: 1,
    rows: [],
    pages: 1,
    loading: true,
    error: "",
    dash: null,
    routes: [],
    sel: "", // the request opened in the side panel (wide screens only)
    _seq: 0,

    init: function () {
      var self = this;
      self.readUrl();
      var boxInUrl = !!rv.params().box;
      window.addEventListener("popstate", function () { self.readUrl(); self.load(); });
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        // A link to the "all" box is for managers only; fall back instead of showing a 403.
        if (self.box === "all" && !self.isManager) self.box = "to_me";
        self.loadDash().then(function () {
          // Nothing waits for me but my own requests are moving: open "mine" instead of an empty list.
          var d = self.dash;
          if (!boxInUrl && d && d.to_me === 0 && d.mine_active + d.mine_changes > 0) self.box = "mine";
          self.load();
        });
        api.get("/reviews/routes", { all: self.isManager ? 1 : 0 }).then(function (list) { self.routes = list; }, function () {});
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },

    get canSubmit() { return rv.level() >= 2; },
    get isManager() { return rv.level() >= 3; },
    get boxes() { return this.isManager ? ["to_me", "mine", "involved", "all"] : ["to_me", "mine", "involved"]; },

    readUrl: function () {
      var p = rv.params();
      this.box = ["to_me", "mine", "involved", "all"].indexOf(p.box) >= 0 ? p.box : "to_me";
      this.status = STATUSES.indexOf(p.status) >= 0 ? p.status : "";
      this.route = p.route || "";
      this.overdue = p.overdue === "1";
      this.q = p.q || "";
      this.page = parseInt(p.page, 10) > 0 ? parseInt(p.page, 10) : 1;
    },
    writeUrl: function () {
      var parts = [];
      var add = function (k, v) { if (v !== "" && v !== null && v !== undefined) parts.push(k + "=" + encodeURIComponent(v)); };
      add("box", this.box !== "to_me" ? this.box : "");
      add("status", this.status);
      add("route", this.route);
      add("overdue", this.overdue ? 1 : "");
      add("q", this.q.trim());
      add("page", this.page > 1 ? this.page : "");
      history.replaceState(null, "", location.pathname + (parts.length ? "?" + parts.join("&") : ""));
    },

    reload: function () { this.loadDash(); return this.load(); },

    loadDash: function () {
      var self = this;
      return api.get("/reviews/dashboard").then(function (d) { self.dash = d; }, function (err) { self.error = errorText(err); });
    },

    load: function () {
      var self = this;
      var seq = ++self._seq;
      self.loading = true;
      self.error = "";
      return api.get("/reviews/requests", {
        box: self.box, status: self.status, q: self.q.trim(), route: self.route,
        overdue: self.overdue ? 1 : "", page: self.page, size: 25,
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
        function (err) { if (seq !== self._seq) return; self.loading = false; self.rows = []; self.error = errorText(err); }
      );
    },

    open: function (e) { if (whPanel.take(e.click)) this.sel = e.no; },
    closePanel: function () { this.sel = ""; whPanel.closed(); },

    apply: function () { this.page = 1; this.writeUrl(); return this.load(); },
    // Another box: the other filters stay (they are only narrowing the search).
    setBox: function (b) { this.box = b; return this.apply(); },
    // KPI links start a new search.
    quick: function (box, status, overdue) {
      this.box = box;
      this.status = status || "";
      this.overdue = !!overdue;
      this.route = "";
      this.q = "";
      return this.apply();
    },
    go: function (page) {
      this.page = page;
      this.writeUrl();
      this.load();
      window.scrollTo(0, 0);
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("reviewIndexPage", reviewIndexPage); });

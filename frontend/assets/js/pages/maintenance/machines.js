// Machine register: search, retired machines toggle, pagination.
function maintMachinesPage() {
  return {
    q: "",
    inactive: false,
    items: [],
    page: 1,
    pages: 1,
    loading: true,
    error: "",
    _seq: 0,

    init: function () {
      var self = this;
      var p = mx.params();
      self.q = p.q || "";
      self.inactive = p.inactive === "1";
      Alpine.store("me").load().then(function (me) { if (me) self.load(); }, function (err) { self.loading = false; self.error = errorText(err); });
    },
    get canManage() { return mx.level() >= 3; },

    load: function () {
      var self = this;
      var seq = ++self._seq;
      self.loading = true;
      self.error = "";
      return api.get("/maintenance/machines", { q: self.q.trim(), inactive: self.inactive ? 1 : 0, page: self.page, size: 50 }).then(
        function (r) {
          if (seq !== self._seq) return;
          self.items = r.items;
          self.pages = r.pages;
          self.page = r.page;
          self.loading = false;
          var parts = [];
          if (self.q.trim()) parts.push("q=" + encodeURIComponent(self.q.trim()));
          if (self.inactive) parts.push("inactive=1");
          history.replaceState(null, "", location.pathname + (parts.length ? "?" + parts.join("&") : ""));
        },
        function (err) { if (seq !== self._seq) return; self.loading = false; self.error = errorText(err); }
      );
    },
    apply: function () { this.page = 1; return this.load(); },
    go: function (page) { this.page = page; this.load(); window.scrollTo(0, 0); },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("maintMachinesPage", maintMachinesPage); });

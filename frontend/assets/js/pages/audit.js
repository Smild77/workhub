// Audit log (staff only): search, module filter, pagination.
function auditPage() {
  return {
    allowed: false,
    denied: false,
    q: "",
    module: "",
    modules: ["core", "maintenance", "review", "documents"],
    items: [],
    page: 1,
    pages: 1,
    loading: true,
    error: "",
    _seq: 0,

    init: function () {
      var self = this;
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (!me.is_staff) { self.denied = true; self.loading = false; return; }
        self.allowed = true;
        return self.load();
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },

    load: function () {
      var self = this;
      var seq = ++self._seq;
      self.loading = true;
      self.error = "";
      return api.get("/audit", { q: self.q.trim(), module: self.module, page: self.page, size: 50 }).then(
        function (r) {
          if (seq !== self._seq) return;
          self.items = r.items;
          self.pages = r.pages;
          self.page = r.page;
          self.loading = false;
        },
        function (err) { if (seq !== self._seq) return; self.loading = false; self.error = errorText(err); }
      );
    },
    apply: function () { this.page = 1; return this.load(); },
    go: function (page) { this.page = page; this.load(); window.scrollTo(0, 0); },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("auditPage", auditPage); });

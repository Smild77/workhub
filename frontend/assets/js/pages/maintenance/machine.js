// Machine detail: stats, QR, repair history (paginated).
function maintMachinePage() {
  return {
    code: "",
    m: null,
    rows: [],
    page: 1,
    pages: 1,
    loading: true,
    error: "",

    init: function () {
      var self = this;
      self.code = mx.params().code || "";
      self.error = "";
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        return api.get("/maintenance/machines/" + encodeURIComponent(self.code)).then(function (m) {
          self.m = m;
          document.title = m.code + " " + m.name;
          return self.load();
        });
      }).catch(function (err) { self.loading = false; self.error = errorText(err); });
    },
    can: function (a) { return !!this.m && this.m.actions.indexOf(a) >= 0; },

    load: function () {
      var self = this;
      self.loading = true;
      return api.get("/maintenance/machines/" + encodeURIComponent(self.code) + "/tickets", { page: self.page, size: 15 }).then(
        function (r) { self.rows = r.items; self.pages = r.pages; self.page = r.page; self.loading = false; },
        function (err) { self.loading = false; self.error = errorText(err); }
      );
    },
    go: function (page) { this.page = page; this.load(); },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("maintMachinePage", maintMachinePage); });

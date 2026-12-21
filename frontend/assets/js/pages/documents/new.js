// New document: pick a category, then a form (an active template) -> fill.html?template=ID
function documentsNewPage() {
  return {
    groups: [],
    cats: {},
    current: 0,
    loading: true,
    ready: false,
    error: "",

    init: function () {
      var self = this;
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (dc.level() < 2) { self.loading = false; self.error = i18n.t("errors.forbidden"); return; }
        return self.load();
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },

    load: function () {
      var self = this;
      self.loading = true;
      self.error = "";
      return Promise.all([api.get("/documents/templates"), api.get("/documents/categories")]).then(
        function (res) {
          self.groups = res[0];
          res[1].forEach(function (c) { self.cats[c.id] = c; });
          var want = parseInt(dc.params().category, 10);
          var known = self.groups.some(function (g) { return g.category.id === want; });
          self.current = known ? want : (self.groups.length ? self.groups[0].category.id : 0);
          self.loading = false;
          self.ready = true;
        },
        function (err) { self.loading = false; self.error = errorText(err); }
      );
    },

    get templates() {
      var id = this.current;
      var g = this.groups.filter(function (x) { return x.category.id === id; })[0];
      return g ? g.templates : [];
    },
    get reviewHint() {
      var c = this.cats[this.current];
      if (!c) return "";
      return c.needs_review ? i18n.t("documents.new.review_via", { route: c.review_route_name }) : i18n.t("documents.new.no_review");
    },
    pick: function (id) { this.current = id; },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("documentsNewPage", documentsNewPage); });

// Route list (MANAGE): active and inactive routes, each links to the editor.
function reviewRoutesPage() {
  return {
    routes: [],
    loading: true,
    error: "",
    allowed: false,

    init: function () {
      var self = this;
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (rv.level() < 3) { self.loading = false; self.error = i18n.t("errors.forbidden"); return; }
        self.allowed = true;
        return self.load().then(function () {
          if (rv.params().saved) {
            Alpine.store("toast").show(i18n.t("review.toast.route_saved"));
            history.replaceState(null, "", location.pathname);
          }
        });
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },

    load: function () {
      var self = this;
      self.loading = true;
      self.error = "";
      return api.get("/reviews/routes", { all: 1 }).then(
        function (list) { self.routes = list; self.loading = false; },
        function (err) { self.loading = false; self.error = errorText(err); }
      );
    },

    // "Chief → Accounting → Manager"
    summary: function (r) { return r.steps.map(function (s) { return s.name; }).join(" → "); },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("reviewRoutesPage", reviewRoutesPage); });

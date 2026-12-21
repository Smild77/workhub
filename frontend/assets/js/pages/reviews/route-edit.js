// Create or edit a route (?id=). The steps are sent as a whole every time.
function reviewRouteEditPage() {
  var FIELDS = ["name", "description", "steps", "is_active"];
  var page = {
    id: "",
    f: { name: "", description: "", is_active: true },
    errs: {},
    general: [],
    loadError: "",
    ready: false,
    busy: false,

    init: function () {
      var self = this;
      self.id = rv.params().id || "";
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (rv.level() < 3) { self.loadError = i18n.t("errors.forbidden"); return; }
        return self.loadGroups().then(function () {
          if (!self.id) { self.addStep(); self.ready = true; return; }
          return api.get("/reviews/routes/" + encodeURIComponent(self.id)).then(function (r) {
            self.f = { name: r.name, description: r.description, is_active: r.is_active };
            self.loadSteps(r.steps);
            self.ready = true;
          });
        });
      }).catch(function (err) { self.loadError = errorText(err); });
    },

    get stepsError() { return this.errs.steps || ""; },

    save: function () {
      var self = this;
      if (self.busy) return;
      self.errs = {};
      self.general = [];
      var early = {};
      if (!self.f.name.trim()) early.name = i18n.t("errors.required");
      var problem = self.stepsProblem();
      if (problem) early.steps = i18n.t(problem);
      if (Object.keys(early).length) { self.errs = early; return; }
      var body = { name: self.f.name.trim(), description: self.f.description, is_active: !!self.f.is_active, steps: self.stepsPayload() };
      self.busy = true;
      var request = self.id ? api.patch("/reviews/routes/" + encodeURIComponent(self.id), body) : api.post("/reviews/routes", body);
      request.then(
        function () { location.href = "/reviews/routes.html?saved=1"; },
        function (err) {
          self.busy = false;
          var r = rv.formErrors(err, FIELDS);
          self.errs = r.fields;
          self.general = r.general;
          window.scrollTo(0, 0);
        }
      );
    },
  };
  return rv.withSteps(page);
}
document.addEventListener("alpine:init", function () { Alpine.data("reviewRouteEditPage", reviewRouteEditPage); });

// Send a new request: a ready-made route or custom steps, plus files. Server errors are shown next to the fields.
function reviewNewPage() {
  var FIELDS = ["title", "description", "due_date", "route", "route_id", "steps", "files"];
  var page = {
    f: { title: "", description: "", due_date: "" },
    routes: [],
    routeId: "", // a route id as text, or "custom"
    files: [],
    errs: {},
    general: [],
    loadError: "",
    ready: false,
    busy: false,
    today: "",

    init: function () {
      var self = this;
      var now = new Date();
      self.today = now.getFullYear() + "-" + ("0" + (now.getMonth() + 1)).slice(-2) + "-" + ("0" + now.getDate()).slice(-2);
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (rv.level() < 2) { self.loadError = i18n.t("errors.forbidden"); return; }
        return Promise.all([api.get("/reviews/routes"), self.loadGroups()]).then(function (res) {
          self.routes = res[0];
          var wanted = rv.params().route;
          if (wanted && self.routes.some(function (r) { return String(r.id) === wanted; })) self.routeId = wanted;
          else self.routeId = self.routes.length ? String(self.routes[0].id) : "custom";
          if (self.routeId === "custom") self.addStep();
          self.ready = true;
        });
      }).catch(function (err) { self.loadError = errorText(err); });
    },

    get chosenRoute() {
      var id = this.routeId;
      return this.routes.filter(function (r) { return String(r.id) === id; })[0] || null;
    },
    get stepsError() { return this.errs.steps || ""; },

    stepPeople: function (s) {
      var names = s.reviewers.map(function (p) { return p.name; });
      if (s.group) names.push(i18n.t("review.builder.group_chip", { name: s.group.name }));
      return names.join(", ");
    },

    pickRoute: function (v) {
      this.routeId = v;
      this.errs = {};
      if (v === "custom" && !this.steps.length) this.addStep();
    },

    addFiles: function (input) {
      var self = this;
      rv.pickedFiles(input).forEach(function (f) { self.files.push(f); });
      input.value = ""; // the list above is the truth; picking again adds more
    },
    removeFile: function (i) { this.files.splice(i, 1); },

    submit: function () {
      var self = this;
      if (self.busy) return;
      self.errs = {};
      self.general = [];
      var early = {};
      if (!self.f.title.trim()) early.title = i18n.t("errors.required");
      if (self.routeId === "custom") {
        var problem = self.stepsProblem();
        if (problem) early.steps = i18n.t(problem);
      }
      if (Object.keys(early).length) { self.errs = early; return; }
      var form = new FormData();
      form.append("title", self.f.title);
      form.append("description", self.f.description);
      if (self.f.due_date) form.append("due_date", self.f.due_date);
      if (self.routeId === "custom") form.append("steps", JSON.stringify(self.stepsPayload()));
      else form.append("route_id", self.routeId);
      self.files.forEach(function (file) { form.append("files", file); });
      self.busy = true;
      api.upload("/reviews/requests", form).then(
        function (r) { location.href = "/reviews/request.html?no=" + encodeURIComponent(r.number) + "&created=1"; },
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
document.addEventListener("alpine:init", function () { Alpine.data("reviewNewPage", reviewNewPage); });

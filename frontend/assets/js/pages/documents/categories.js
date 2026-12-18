// Categories (managers): list, create, edit. Groups and review routes come from the review module.
function documentsCategoriesPage() {
  var FIELDS = ["name", "prefix", "group_ids", "review_route_id", "order", "is_active"];
  return {
    list: [],
    groups: [],
    routes: [],
    groupsDenied: false,
    routesDenied: false,
    editing: false,
    f: { id: 0, name: "", prefix: "", review_route_id: "", group_ids: [], order: 0, is_active: true, has_documents: false, original_prefix: "" },
    errs: {},
    general: [],
    error: "",
    ready: false,
    busy: false,

    init: function () {
      var self = this;
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (dc.level() < 3) { self.error = i18n.t("errors.forbidden"); return; }
        return self.load();
      }, function (err) { self.error = errorText(err); });
    },

    load: function () {
      var self = this;
      self.error = "";
      return Promise.all([
        api.get("/documents/categories", { all: 1 }),
        api.get("/reviews/groups").then(function (g) { self.groupsDenied = false; return g; }, function () { self.groupsDenied = true; return []; }),
        api.get("/reviews/routes", { all: 1 }).then(function (r) { self.routesDenied = false; return r; }, function () { self.routesDenied = true; return []; }),
      ]).then(
        function (res) {
          self.list = res[0];
          self.groups = res[1];
          self.routes = res[2];
          self.ready = true;
        },
        function (err) { self.error = errorText(err); }
      );
    },

    resetErrors: function () { this.errs = {}; this.general = []; },
    startNew: function () {
      var next = this.list.reduce(function (m, c) { return Math.max(m, c.order); }, 0) + 1;
      this.f = { id: 0, name: "", prefix: "", review_route_id: "", group_ids: [], order: next, is_active: true, has_documents: false, original_prefix: "" };
      this.resetErrors();
      this.editing = true;
      this.scrollUp();
    },
    startEdit: function (c) {
      this.f = {
        id: c.id, name: c.name, prefix: c.prefix, original_prefix: c.prefix, has_documents: c.has_documents,
        review_route_id: c.review_route ? String(c.review_route.id) : "",
        group_ids: c.groups.map(function (g) { return g.id; }),
        order: c.order, is_active: c.is_active,
      };
      this.resetErrors();
      this.editing = true;
      this.scrollUp();
    },
    cancelEdit: function () { this.editing = false; this.resetErrors(); },
    scrollUp: function () { window.scrollTo({ top: 0, behavior: "smooth" }); },

    toggleGroup: function (id, on) {
      var ids = this.f.group_ids.filter(function (x) { return x !== id; });
      if (on) ids.push(id);
      this.f.group_ids = ids;
    },

    save: function () {
      var self = this;
      if (self.busy) return;
      self.resetErrors();
      var f = self.f;
      var body = {
        name: f.name.trim(),
        review_route_id: f.review_route_id === "" ? null : parseInt(f.review_route_id, 10),
        order: parseInt(f.order, 10) || 0,
        is_active: !!f.is_active,
      };
      var prefix = f.prefix.trim().toUpperCase();
      if (!f.id || prefix !== f.original_prefix) body.prefix = prefix;
      if (!self.groupsDenied) body.group_ids = f.group_ids;
      if (self.routesDenied) delete body.review_route_id; // we could not list the routes: leave the route as it is
      self.busy = true;
      var req = f.id ? api.patch("/documents/categories/" + f.id, body) : api.post("/documents/categories", body);
      req.then(
        function () {
          self.busy = false;
          self.editing = false;
          Alpine.store("toast").show(i18n.t("documents.cat.toast_saved"));
          self.load();
        },
        function (err) {
          self.busy = false;
          var list = err.errors || [];
          if (!list.length) { self.general = [errorText(err)]; return; }
          list.forEach(function (e) {
            if (FIELDS.indexOf(e.field) >= 0) { if (!self.errs[e.field]) self.errs[e.field] = fieldErrorText(e); }
            else self.general.push(fieldErrorText(e));
          });
        }
      );
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("documentsCategoriesPage", documentsCategoriesPage); });

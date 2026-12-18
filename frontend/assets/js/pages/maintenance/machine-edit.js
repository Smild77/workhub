// Add / edit a machine (MANAGE level).
function maintMachineEditPage() {
  var FIELDS = ["code", "name", "location", "note", "is_active"];
  return {
    code: "",
    f: { code: "", name: "", location: "", note: "", is_active: true },
    errs: {},
    general: [],
    loadError: "",
    ready: false,
    busy: false,

    init: function () {
      var self = this;
      self.code = mx.params().code || "";
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (mx.level() < 3) { self.loadError = i18n.t("errors.forbidden"); return; }
        if (!self.code) { self.ready = true; return; }
        return api.get("/maintenance/machines/" + encodeURIComponent(self.code)).then(function (m) {
          if (m.actions.indexOf("edit") < 0) { self.loadError = i18n.t("errors.forbidden"); return; }
          self.f = { code: m.code, name: m.name, location: m.location, note: m.note, is_active: m.is_active };
          self.ready = true;
        });
      }).catch(function (err) { self.loadError = errorText(err); });
    },

    submit: function () {
      var self = this;
      if (self.busy) return;
      self.errs = {};
      self.general = [];
      self.busy = true;
      var body = { code: self.f.code.trim(), name: self.f.name, location: self.f.location, note: self.f.note, is_active: !!self.f.is_active };
      var request = self.code
        ? api.patch("/maintenance/machines/" + encodeURIComponent(self.code), body)
        : api.post("/maintenance/machines", body);
      request.then(
        function (m) { location.href = "/maintenance/machine.html?code=" + encodeURIComponent(m.code); },
        function (err) {
          self.busy = false;
          var r = mx.formErrors(err, FIELDS);
          self.errs = r.fields;
          self.general = r.general;
        }
      );
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("maintMachineEditPage", maintMachineEditPage); });

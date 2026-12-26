// Completion report: cause, what was done, parts, time, photos after the repair.
function maintCompletePage() {
  var FIELDS = ["cause", "action_taken", "parts_used", "cost", "work_minutes", "note", "files"];
  return {
    no: "",
    t: null,
    f: { cause: "", action_taken: "", parts_used: "", cost: "", work_minutes: "", note: "" },
    picked: [],
    errs: {},
    general: [],
    error: "",
    busy: false,

    init: function () {
      var self = this;
      self.no = mx.params().no || "";
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        return api.get("/maintenance/tickets/" + encodeURIComponent(self.no)).then(function (t) {
          if (t.actions.indexOf("complete") < 0) { self.error = i18n.t("maintenance.complete.not_allowed"); return; }
          // Sent back before: start from the last report, or sending again would wipe it.
          var r = t.report;
          if (r) {
            ["cause", "action_taken", "parts_used", "cost"].forEach(function (k) { self.f[k] = r[k] || ""; });
            self.f.work_minutes = r.work_minutes === null ? "" : r.work_minutes;
          }
          self.t = t;
        });
      }).catch(function (err) { self.error = errorText(err); });
    },

    submit: function () {
      var self = this;
      if (self.busy) return;
      self.errs = {};
      self.general = [];
      if (!self.f.action_taken.trim()) { self.errs = { action_taken: i18n.t("errors.action_taken_required") }; return; }
      var form = new FormData();
      ["cause", "action_taken", "parts_used", "cost", "note"].forEach(function (k) { form.append(k, self.f[k]); });
      if (String(self.f.work_minutes).trim() !== "") form.append("work_minutes", self.f.work_minutes);
      mx.pickedFiles(self.$refs.files).forEach(function (file) { form.append("files", file); });
      self.busy = true;
      api.upload("/maintenance/tickets/" + encodeURIComponent(self.no) + "/complete", form).then(
        function () { location.href = "/maintenance/ticket.html?no=" + encodeURIComponent(self.no) + "&completed=1"; },
        function (err) {
          self.busy = false;
          if (err.status === 409) { self.error = i18n.t("maintenance.status_changed"); return; }
          var r = mx.formErrors(err, FIELDS);
          self.errs = r.fields;
          self.general = r.general;
          window.scrollTo(0, 0);
        }
      );
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("maintCompletePage", maintCompletePage); });

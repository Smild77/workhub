// Record work that is already done (create) or correct such an entry (?edit=MR-...).
// ?machine=CODE comes from the QR sticker or the machine page.
function maintLogPage() {
  var FIELDS = ["machine", "location", "work_date", "title", "action_taken", "cost", "files"];
  function blank(machine) {
    return { machine: machine || "", location: "", work_date: mx.today(), title: "", action_taken: "", cost: "" };
  }
  return {
    editNo: "",
    canLog: false,
    machines: [],
    f: blank(),
    orig: null,
    today: mx.today(),
    worker: "",
    sentBack: "",
    suggestions: [],
    picked: [],
    errs: {},
    general: [],
    loadError: "",
    notice: "",
    ready: false,
    busy: false,
    draft: null,
    restored: false,
    draftSaved: false,

    init: function () {
      var self = this;
      var p = mx.params();
      var code = (p.machine || "").toUpperCase();
      self.editNo = p.edit || "";
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        self.worker = me.display_name;
        return api.get("/maintenance/logs/options", { machine: self.editNo ? "" : code }).then(function (o) {
          if (!o.can_log) { self.loadError = i18n.t("errors.forbidden"); return; }
          self.canLog = true;
          self.suggestions = o.suggestions;
          return mx.allMachines(false).then(function (list) {
            self.machines = list;
            if (self.editNo) return self.loadForEdit();
            if (code) {
              if (list.some(function (m) { return m.code === code; })) self.f.machine = code;
              else self.notice = i18n.t("maintenance.form.machine_unknown", { code: p.machine });
            }
            self.ready = true;
            self.startDraft(code);
          });
        });
      }).catch(function (err) { self.loadError = errorText(err); });
    },

    // Kept on this device until it is sent. A draft for another machine is not put under the scanned one.
    startDraft: function (fromQr) {
      var self = this;
      self.draft = formDraft("wh-draft:maintenance:log");
      var old = self.draft.read();
      if (old && (!fromQr || old.machine === fromQr) && (old.title || old.action_taken || old.cost || old.location)) {
        self.f = Object.assign(self.f, old);
        self.restored = true;
        if (self.f.machine !== fromQr) self.loadSuggestions();
      }
      self.$watch(function () { return JSON.stringify(self.f); }, function () {
        self.draftSaved = false;
        if (!self.f.title && !self.f.action_taken && !self.f.cost) { self.draft.clear(); return; }
        self.draft.schedule(self.f, function () { self.draftSaved = true; });
      });
    },
    discardDraft: function () {
      this.draft.clear();
      this.restored = false;
      this.draftSaved = false;
      this.f = blank(this.f.machine);
    },

    loadForEdit: function () {
      var self = this;
      return api.get("/maintenance/tickets/" + encodeURIComponent(self.editNo)).then(function (t) {
        if (!t.is_log || t.actions.indexOf("edit") < 0) { self.loadError = i18n.t("errors.forbidden"); return; }
        if (t.machine && !self.machines.some(function (m) { return m.code === t.machine.code; })) {
          self.machines.push({ code: t.machine.code, name: t.machine.name, location: t.machine.location });
        }
        var report = t.report || {};
        self.f = {
          machine: t.machine ? t.machine.code : "",
          location: t.location || "",
          work_date: t.work_date,
          title: t.title,
          action_taken: report.action_taken || "",
          cost: report.cost || "",
        };
        self.orig = JSON.parse(JSON.stringify(self.f));
        self.worker = t.assignee ? t.assignee.name : "";
        if (t.status === "in_progress") self.sentBack = mx.rejectNote(t);
        self.ready = true;
        self.loadSuggestions();
      });
    },

    pickMachine: function (code) {
      this.f.machine = code;
      this.notice = "";
      // A reload must bring back what is being typed for the machine picked here, not for the scanned one.
      if (!this.editNo && mx.params().machine) {
        history.replaceState(null, "", location.pathname + (code ? "?machine=" + encodeURIComponent(code) : ""));
      }
      this.loadSuggestions();
    },

    loadSuggestions: function () {
      var self = this, code = self.f.machine;
      self.suggestions = [];
      if (!code) return;
      api.get("/maintenance/logs/options", { machine: code }).then(
        function (o) { if (self.f.machine === code) self.suggestions = o.suggestions; },
        function () { /* the shortcuts are optional */ }
      );
    },

    // Copy the words of an earlier job (never its cost). Ask before replacing something typed by hand.
    reuse: function (s) {
      var self = this;
      function typed(key) {
        var v = self.f[key].trim();
        return !!v && v !== s[key] && !self.suggestions.some(function (x) { return x[key] === v; });
      }
      function fill() { self.f.title = s.title; self.f.action_taken = s.action_taken; }
      if (!typed("title") && !typed("action_taken")) return fill();
      confirmDialog({ title: i18n.t("maintenance.log.reuse_title"), confirm: i18n.t("maintenance.log.reuse_confirm"), danger: false }).then(function (ok) {
        if (ok) fill();
      });
    },

    submit: function () {
      var self = this;
      if (self.busy) return;
      self.errs = {};
      self.general = [];
      var f = self.f, early = {};
      if (!f.work_date) early.work_date = i18n.t("errors.required");
      else if (f.work_date > mx.today()) early.work_date = i18n.t("errors.work_date_future");
      if (!f.title.trim()) early.title = i18n.t("errors.required");
      if (!f.action_taken.trim()) early.action_taken = i18n.t("errors.action_taken_required");
      if (!f.machine && !f.location.trim()) early.location = i18n.t("errors.place_required");
      if (Object.keys(early).length) { self.errs = early; self.showError(); return; }

      // The area field is hidden once a machine is chosen: keep what the entry already had, send nothing new.
      var location_ = !f.machine ? f.location : self.orig && self.orig.machine === f.machine ? self.orig.location : "";
      var form = new FormData();
      form.append("machine", f.machine);
      form.append("location", location_);
      ["work_date", "title", "action_taken", "cost"].forEach(function (k) { form.append(k, f[k]); });
      mx.pickedFiles(self.$refs.files).forEach(function (file) { form.append("files", file); });
      self.busy = true;
      var url = "/maintenance/logs" + (self.editNo ? "/" + encodeURIComponent(self.editNo) : "");
      api.upload(url, form).then(
        function (t) {
          if (self.draft) self.draft.clear();
          location.href = t.machine
            ? "/maintenance/machine-log.html?code=" + encodeURIComponent(t.machine.code) + "&saved=" + encodeURIComponent(t.number)
            : "/maintenance/ticket.html?no=" + encodeURIComponent(t.number) + "&logged=1";
        },
        function (err) {
          self.busy = false;
          if (err.status === 409) { self.general = [i18n.t("maintenance.status_changed")]; window.scrollTo(0, 0); return; }
          var r = mx.formErrors(err, FIELDS);
          self.errs = r.fields;
          self.general = r.general;
          self.showError();
        }
      );
    },

    // Bring the first problem into view (the save button is at the bottom of a long form on a phone).
    showError: function () {
      var self = this;
      self.$nextTick(function () {
        var el = self.$root.querySelector(".has-error");
        if (el && !self.general.length) el.scrollIntoView({ block: "center" });
        else window.scrollTo(0, 0);
      });
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("maintLogPage", maintLogPage); });

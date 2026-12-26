// Report a repair (create) or edit a ticket (?edit=MR-...). ?machine=CODE comes from the QR sticker.
function maintNewPage() {
  var FIELDS = ["title", "description", "machine", "location", "priority", "due_date", "files"];
  return {
    editNo: "",
    machines: [],
    canLog: false, // may record finished work: shows the switch to log.html
    f: { machine: "", location: "", title: "", description: "", priority: 2, due_date: "" },
    orig: null,
    recent: [],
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

    get rows() { return this.recent; },
    get machineInfo() {
      var code = this.f.machine;
      return code ? this.machines.filter(function (m) { return m.code === code; })[0] || null : null;
    },

    init: function () {
      var self = this;
      var p = mx.params();
      self.editNo = p.edit || "";
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (mx.level() < 2) { self.loadError = i18n.t("errors.forbidden"); return; }
        return mx.allMachines(false).then(function (list) {
          self.machines = list;
          if (self.editNo) return self.loadForEdit();
          if (p.machine) {
            var code = p.machine.toUpperCase();
            if (list.some(function (m) { return m.code === code; })) self.pickMachine(code);
            else self.notice = i18n.t("maintenance.form.machine_unknown", { code: p.machine });
          }
          self.ready = true;
          self.startDraft(!!p.machine);
          api.get("/maintenance/logs/options").then(
            function (r) { self.canLog = r.can_log; },
            function () { /* the switch is optional */ }
          );
        });
      }).catch(function (err) { self.loadError = errorText(err); });
    },

    // What was typed is kept on this device until the request is sent (phones lose tabs).
    startDraft: function (fromQr) {
      var self = this;
      self.draft = formDraft("wh-draft:maintenance:new");
      var old = self.draft.read();
      if (old && !fromQr && (old.title || old.description || old.location)) {
        self.f = Object.assign(self.f, old);
        self.restored = true;
      }
      self.$watch(function () { return JSON.stringify(self.f); }, function () {
        self.draftSaved = false;
        if (!self.f.title && !self.f.description) { self.draft.clear(); return; }
        self.draft.schedule(self.f, function () { self.draftSaved = true; });
      });
    },
    discardDraft: function () {
      this.draft.clear();
      this.restored = false;
      this.draftSaved = false;
      this.f = { machine: this.f.machine, location: "", title: "", description: "", priority: 2, due_date: "" };
    },

    loadForEdit: function () {
      var self = this;
      return api.get("/maintenance/tickets/" + encodeURIComponent(self.editNo)).then(function (t) {
        if (t.actions.indexOf("edit") < 0) { self.loadError = i18n.t("errors.forbidden"); return; }
        if (t.machine && !self.machines.some(function (m) { return m.code === t.machine.code; })) {
          self.machines.push({ code: t.machine.code, name: t.machine.name, location: t.machine.location });
        }
        self.f = {
          machine: t.machine ? t.machine.code : "",
          location: t.location || "",
          title: t.title,
          description: t.description || "",
          priority: t.priority,
          due_date: t.due_date || "",
        };
        self.orig = JSON.parse(JSON.stringify(self.f));
        self.ready = true;
      });
    },

    pickMachine: function (code) {
      var self = this;
      self.f.machine = code;
      self.recent = [];
      if (!code || self.editNo) return;
      api.get("/maintenance/tickets", { machine: code, tab: "active", size: 25 }).then(
        // A log waiting for its check is work already done, not an open problem.
        function (r) { if (self.f.machine === code) self.recent = r.items.filter(function (it) { return !it.is_log; }).slice(0, 5); },
        function () { /* the hint is optional */ }
      );
    },

    submit: function () {
      var self = this;
      if (self.busy) return;
      self.errs = {};
      self.general = [];
      var f0 = self.f, early = {};
      if (!f0.title.trim()) early.title = i18n.t("errors.required");
      if (!f0.machine && !f0.location.trim()) early.location = i18n.t("errors.place_required");
      if (Object.keys(early).length) { self.errs = early; return; }
      self.busy = true;
      var request;
      if (self.editNo) {
        var body = {};
        var o = self.orig, f = self.f;
        if (f.title !== o.title) body.title = f.title;
        if (f.description !== o.description) body.description = f.description;
        if (f.machine !== o.machine) body.machine = f.machine || null;
        if (f.location !== o.location) body.location = f.location;
        if (f.priority !== o.priority) body.priority = f.priority;
        if (f.due_date !== o.due_date) body.due_date = f.due_date || null;
        request = api.patch("/maintenance/tickets/" + encodeURIComponent(self.editNo), body);
      } else {
        var form = new FormData();
        form.append("title", self.f.title);
        form.append("description", self.f.description);
        form.append("machine", self.f.machine);
        form.append("location", self.f.location);
        form.append("priority", self.f.priority);
        if (self.f.due_date) form.append("due_date", self.f.due_date);
        mx.pickedFiles(self.$refs.files).forEach(function (file) { form.append("files", file); });
        request = api.upload("/maintenance/tickets", form);
      }
      request.then(
        function (t) {
          if (self.draft) self.draft.clear();
          location.href = "/maintenance/ticket.html?no=" + encodeURIComponent(t.number) + (self.editNo ? "&saved=1" : "&created=1");
        },
        function (err) {
          self.busy = false;
          var r = mx.formErrors(err, FIELDS);
          self.errs = r.fields;
          self.general = r.general;
          window.scrollTo(0, 0);
        }
      );
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("maintNewPage", maintNewPage); });

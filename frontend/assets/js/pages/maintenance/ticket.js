// Ticket detail: status, next step, actions (only what the API says), files, timeline, comments, assign.
// `number` is given when it is the side panel of the list; the page itself reads ?no= from the address.
function maintTicketPage(number) {
  var ORDER = ["new", "accepted", "in_progress", "done", "closed"];
  var BUTTON_ORDER = ["complete", "accept", "start", "verify", "wait_parts", "reject", "cancel"];
  var NOTE_ACTIONS = ["wait_parts", "reject", "cancel"];
  var STYLES = { accept: "", start: "", verify: "success", wait_parts: "secondary", reject: "danger", cancel: "ghost" };
  var HINTS = ["accept", "complete"];
  return {
    no: "",
    t: null,
    loading: true,
    error: "",
    busy: false,
    openNote: "",
    noteText: "",
    noteError: "",
    commentText: "",
    cErrs: {},
    cGeneral: [],
    people: [],
    assignId: "",
    assignError: "",

    init: function () {
      var self = this;
      var p = mx.params();
      self.no = number || p.no || "";
      if (number) p = {};
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (!self.no) { self.loading = false; self.error = errorText({ code: "not_found" }); return; }
        return self.load().then(function () {
          if (p.created) Alpine.store("toast").show(i18n.t("maintenance.toast.created"));
          else if (p.saved) Alpine.store("toast").show(i18n.t("maintenance.toast.saved"));
          else if (p.completed) Alpine.store("toast").show(i18n.t("maintenance.toast.completed"));
          if (p.created || p.saved || p.completed) history.replaceState(null, "", location.pathname + "?no=" + encodeURIComponent(self.no));
        });
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },

    url: function () { return "/maintenance/tickets/" + encodeURIComponent(this.no); },

    load: function () {
      var self = this;
      self.loading = true;
      self.error = "";
      return api.get(self.url()).then(
        function (t) { self.loading = false; self.render(t); },
        function (err) { self.loading = false; self.t = null; self.error = errorText(err); }
      );
    },

    // Show a TicketDetail (from GET or from any action) and prepare the forms.
    render: function (t) {
      var self = this;
      self.t = t;
      if (!number) document.title = t.number + " " + t.title;
      self.assignId = t.assignee ? String(t.assignee.id) : "";
      if (t.actions.indexOf("assign") >= 0 && !self.people.length) {
        api.get("/maintenance/people").then(function (list) { self.people = list; }, function () {});
      }
    },

    can: function (a) { return !!this.t && this.t.actions.indexOf(a) >= 0; },
    get actionKeys() {
      var self = this;
      return BUTTON_ORDER.filter(function (k) { return self.can(k); });
    },
    needsNote: function (k) { return NOTE_ACTIONS.indexOf(k) >= 0; },
    hasHint: function (k) { return HINTS.indexOf(k) >= 0; },
    btnStyle: function (k) { return STYLES[k] || ""; },

    get steps() {
      var t = this.t;
      if (!t || t.status === "cancelled") return [];
      var current = t.status === "waiting_parts" ? "in_progress" : t.status;
      var idx = ORDER.indexOf(current);
      return ORDER.map(function (key, i) {
        return { key: key, state: i < idx || current === "closed" ? "done" : i === idx ? "current" : "todo" };
      });
    },

    get nextText() {
      var t = this.t;
      if (!t) return "";
      var name = t.assignee ? t.assignee.name : "";
      switch (t.status) {
        case "new": return t.assignee ? i18n.t("maintenance.next.new_assigned", { name: name }) : i18n.t("maintenance.next.new");
        case "accepted": return i18n.t("maintenance.next.accepted", { name: name });
        case "in_progress": return i18n.t("maintenance.next.in_progress", { name: name });
        case "waiting_parts": return i18n.t("maintenance.next.waiting_parts");
        case "done": return i18n.t("maintenance.next.done", { name: t.reporter.name });
        case "closed": return i18n.t("maintenance.next.closed", { when: fmt.datetime(t.closed_at) });
        case "cancelled": return i18n.t("maintenance.next.cancelled");
      }
      return "";
    },

    filesOf: function (kind) { return this.t ? this.t.files.filter(function (f) { return f.kind === kind; }) : []; },
    get filesBefore() { return this.filesOf("before"); },
    get filesAfter() { return this.filesOf("after"); },
    get filesOther() { return this.filesOf("comment"); },

    // Server said the status is not what we showed: reload.
    failed: function (err) {
      var self = this;
      self.busy = false;
      if (err.status === 409) {
        Alpine.store("toast").show(i18n.t("maintenance.status_changed"), "error");
        self.load();
        return;
      }
      Alpine.store("toast").show(errorText(err), "error");
    },

    toggleNote: function (k) {
      this.openNote = this.openNote === k ? "" : k;
      this.noteText = "";
      this.noteError = "";
    },

    run: function (key, note) {
      var self = this;
      if (self.busy) return;
      self.noteError = "";
      if (self.needsNote(key) && !(note || "").trim()) { self.noteError = i18n.t("errors.note_required"); return; }
      if (key === "cancel") {
        return confirmDialog({ title: i18n.t("maintenance.cancel_confirm"), confirm: i18n.t("maintenance.confirm_action", { label: i18n.t("maintenance.action.cancel") }) }).then(function (ok) {
          if (ok) self.send(key, note);
        });
      }
      return self.send(key, note);
    },

    send: function (key, note) {
      var self = this;
      self.busy = true;
      api.post(self.url() + "/actions/" + key, self.needsNote(key) ? { note: note.trim() } : {}).then(
        function (t) {
          self.busy = false;
          self.openNote = "";
          self.noteText = "";
          self.render(t);
          self.$dispatch("ticket-changed");
          Alpine.store("toast").show(i18n.t("maintenance.toast." + key));
          Alpine.store("bell").refresh();
        },
        function (err) {
          if (err.errors && err.errors.length && err.status !== 409) {
            var r = mx.formErrors(err);
            var texts = r.general.concat(Object.keys(r.fields).map(function (k) { return r.fields[k]; }));
            self.busy = false;
            self.noteError = texts.join(" ");
            if (!self.needsNote(key)) Alpine.store("toast").show(self.noteError, "error");
            return;
          }
          self.failed(err);
        }
      );
    },

    assign: function () {
      var self = this;
      if (self.busy) return;
      self.assignError = "";
      self.busy = true;
      api.post(self.url() + "/assign", { assignee_id: self.assignId ? parseInt(self.assignId, 10) : null }).then(
        function (t) { self.busy = false; self.render(t); Alpine.store("toast").show(i18n.t("maintenance.toast.assigned")); },
        function (err) {
          if (err.errors && err.errors.length) { self.busy = false; self.assignError = fieldErrorText(err.errors[0]); return; }
          self.failed(err);
        }
      );
    },

    sendComment: function () {
      var self = this;
      if (self.busy) return;
      self.cErrs = {};
      self.cGeneral = [];
      var picked = mx.pickedFiles(self.$refs.cfiles);
      if (!self.commentText.trim() && !picked.length) { self.cErrs = { text: i18n.t("errors.comment_empty") }; return; }
      var form = new FormData();
      form.append("text", self.commentText);
      picked.forEach(function (f) { form.append("files", f); });
      self.busy = true;
      api.upload(self.url() + "/comments", form).then(
        function (t) {
          self.busy = false;
          self.commentText = "";
          if (self.$refs.cfiles) self.$refs.cfiles.value = "";
          self.render(t);
          Alpine.store("toast").show(i18n.t("maintenance.toast.comment"));
        },
        function (err) {
          if (err.status === 409 || !(err.errors && err.errors.length)) { self.failed(err); return; }
          self.busy = false;
          var r = mx.formErrors(err, ["text", "files"]);
          self.cErrs = r.fields;
          self.cGeneral = r.general;
        }
      );
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("maintTicketPage", maintTicketPage); });

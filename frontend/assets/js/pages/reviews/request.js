// One review request: where it stands, stepper with every reviewer, versions, timeline and the actions the API allows.
// `number` is given when it is the side panel of the list; the page itself reads ?no= from the address.
function reviewRequestPage(number) {
  var MARKS = { approved: "✓", changes: "↺", rejected: "✕", pending: "…", not_needed: "–" };
  return {
    no: "",
    t: null,
    loading: true,
    error: "",
    notFound: false,
    busy: false,
    // decide
    turn: 0,
    comment: "",
    dErrs: {},
    confirm: "", // "reject" | "cancel"
    // resubmit
    rNote: "",
    rFiles: [],
    rErrs: {},
    // cancel
    cancelNote: "",
    // replace reviewer
    replaceFor: 0,
    replaceQ: "",
    replaceResults: [],
    replaceSearched: false,
    replacing: false,
    replaceError: "",
    // comment
    commentText: "",
    cFiles: [],
    cErrs: {},
    cGeneral: [],

    init: function () {
      var self = this;
      var p = rv.params();
      self.no = number || p.no || "";
      if (number) p = {};
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (!self.no) { self.loading = false; self.notFound = true; return; }
        return self.load().then(function () {
          if (p.created && self.t) {
            Alpine.store("toast").show(i18n.t("review.toast.created"));
            history.replaceState(null, "", location.pathname + "?no=" + encodeURIComponent(self.no));
          }
        });
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },

    url: function () { return "/reviews/requests/" + encodeURIComponent(this.no); },

    load: function () {
      var self = this;
      self.loading = true;
      self.error = "";
      self.notFound = false;
      return api.get(self.url()).then(
        function (t) { self.loading = false; self.render(t); },
        function (err) {
          self.loading = false;
          self.t = null;
          if (err.status === 404) self.notFound = true;
          else self.error = errorText(err);
        }
      );
    },

    // Show a RequestDetail (from GET or from any action) and reset the forms.
    render: function (t) {
      this.t = t;
      if (!number) document.title = t.number + " " + t.title;
      this.turn = t.turn_options.length ? t.turn_options[0].assignment_id : 0;
      this.comment = "";
      this.dErrs = {};
      this.confirm = "";
      this.rNote = "";
      this.rFiles = [];
      this.rErrs = {};
      this.cancelNote = "";
      this.replaceFor = 0;
      this.commentText = "";
      this.cFiles = [];
      this.cErrs = {};
      this.cGeneral = [];
    },

    can: function (a) { return !!this.t && this.t.actions.indexOf(a) >= 0; },
    get options() { return this.t ? this.t.turn_options : []; },

    // ---- What the page says -----------------------------------------------------------------
    get stoppedStep() {
      return this.t ? this.t.steps.filter(function (s) { return s.status === "active"; })[0] || null : null;
    },
    get stoppedStepName() { return this.stoppedStep ? this.stoppedStep.name : ""; },

    get nextText() {
      var t = this.t;
      if (!t) return "";
      var step = this.stoppedStepName;
      switch (t.status) {
        case "in_review":
          return i18n.t("review.next.in_review", { step: step, names: t.waiting_on.join(", "), days: rv.days(rv.daysSince(t.waiting_since)) });
        case "changes": return i18n.t("review.next.changes", { step: step, name: t.submitter.name });
        case "approved": return i18n.t("review.next.approved", { when: fmt.datetime(t.finished_at) });
        case "rejected": return i18n.t("review.next.rejected", { step: step, when: fmt.datetime(t.finished_at) });
        case "cancelled": return i18n.t("review.next.cancelled", { step: step, when: fmt.datetime(t.finished_at) });
      }
      return "";
    },

    // done | current | changes | stopped | skipped | todo  (the highlight only while the request is in review / sent back)
    stepState: function (s) {
      var st = this.t.status;
      if (s.status === "done") return "done";
      if (s.status === "skipped") return "skipped";
      if (s.status === "active") {
        if (st === "in_review") return "current";
        if (st === "changes") return "changes";
        if (st === "rejected" || st === "cancelled") return "stopped";
        return "done";
      }
      return "todo";
    },
    stepMark: function (s) {
      var state = this.stepState(s);
      if (state === "done") return "✓";
      if (state === "stopped") return "✕";
      if (state === "changes") return "!";
      return String(s.order);
    },
    stepNote: function (s) {
      var state = this.stepState(s);
      if (state === "current") return i18n.t("review.step.waiting", { days: rv.days(rv.daysSince(s.started_at)) });
      if (state === "changes") return i18n.t("review.step.sent_back");
      if (state === "stopped") return i18n.t(this.t.status === "rejected" ? "review.step.rejected_here" : "review.step.cancelled_here");
      if (state === "skipped") return i18n.t("review.step.skipped");
      if (state === "done" && s.finished_at) return i18n.t("review.step.passed", { date: fmt.date(s.finished_at) });
      return "";
    },
    // Side panel: who decides in this step ("A or B" when one of them is enough) and the files of the latest version.
    stepPeople: function (s) {
      var names = s.assignments.filter(function (a) { return a.decision !== "not_needed"; }).map(function (a) { return a.reviewer.name; });
      return names.join(s.rule === "any" ? " " + i18n.t("review.or") + " " : ", ");
    },
    get latestFiles() {
      var t = this.t;
      var v = t ? t.versions.filter(function (x) { return x.version === t.version; })[0] : null;
      return v ? v.files : [];
    },

    decisionMark: function (d) { return MARKS[d] || "?"; },
    whoText: function (a) {
      if (a.decided_by && a.decided_by.id !== a.reviewer.id) return i18n.t("review.on_behalf", { by: a.decided_by.name, name: a.reviewer.name });
      return a.reviewer.name;
    },
    eventFiles: function (e) {
      var ids = (e.params && e.params.file_ids) || [];
      return ids.length && this.t ? this.t.comment_files.filter(function (f) { return ids.indexOf(f.id) >= 0; }) : [];
    },

    addFiles: function (list, input) {
      rv.pickedFiles(input).forEach(function (f) { list.push(f); });
      input.value = "";
    },

    // ---- Actions -------------------------------------------------------------------------------
    // The status changed under us (someone else decided first, a new version was sent...): say so and reload.
    failed: function (err) {
      var self = this;
      self.busy = false;
      if (err.status === 409) {
        Alpine.store("toast").show(i18n.t("review.status_changed"), "error");
        self.load();
        return;
      }
      if (err.status === 404) { self.t = null; self.notFound = true; return; }
      Alpine.store("toast").show(errorText(err), "error");
    },

    decide: function (decision, confirmed) {
      var self = this;
      if (self.busy) return;
      self.dErrs = {};
      if (decision !== "approve" && !self.comment.trim()) { self.dErrs = { comment: i18n.t("errors.comment_required") }; return; }
      if (decision === "reject" && !confirmed) { self.confirm = "reject"; return; }
      var opt = self.options.filter(function (o) { return o.assignment_id === self.turn; })[0];
      self.busy = true;
      api.post(self.url() + "/decide", {
        decision: decision,
        comment: self.comment.trim(),
        version: self.t.version, // the version this page shows
        on_behalf_of: opt && opt.on_behalf_of ? opt.on_behalf_of.id : null,
      }).then(
        function (t) {
          self.busy = false;
          self.render(t);
          self.$dispatch("request-changed");
          Alpine.store("toast").show(i18n.t("review.toast." + decision));
          Alpine.store("bell").refresh();
        },
        function (err) {
          if (err.status === 409 || !(err.errors && err.errors.length)) { self.failed(err); return; }
          self.busy = false;
          self.confirm = "";
          var r = rv.formErrors(err, ["comment"]);
          self.dErrs = { comment: r.fields.comment, other: r.general.join(" ") };
        }
      );
    },

    resubmit: function () {
      var self = this;
      if (self.busy) return;
      self.rErrs = {};
      if (!self.rNote.trim() && !self.rFiles.length) { self.rErrs = { note: i18n.t("errors.resubmit_empty") }; return; }
      var form = new FormData();
      form.append("note", self.rNote);
      form.append("version", self.t.version);
      self.rFiles.forEach(function (f) { form.append("files", f); });
      self.busy = true;
      api.upload(self.url() + "/resubmit", form).then(
        function (t) {
          self.busy = false;
          self.render(t);
          self.$dispatch("request-changed");
          Alpine.store("toast").show(i18n.t("review.toast.resubmit"));
          Alpine.store("bell").refresh();
        },
        function (err) {
          if (err.status === 409 || !(err.errors && err.errors.length)) { self.failed(err); return; }
          self.busy = false;
          var r = rv.formErrors(err, ["note", "files"]);
          self.rErrs = r.fields;
          if (r.general.length) self.rErrs.other = r.general.join(" ");
        }
      );
    },

    cancel: function () {
      var self = this;
      if (self.busy) return;
      confirmDialog({ title: i18n.t("review.cancel.confirm"), confirm: i18n.t("review.cancel.yes"), cancel: i18n.t("review.cancel.no") }).then(function (ok) {
        if (!ok) return;
        self.busy = true;
        api.post(self.url() + "/cancel", { note: self.cancelNote.trim() }).then(
          function (t) {
            self.busy = false;
            self.render(t);
            self.$dispatch("request-changed");
            Alpine.store("toast").show(i18n.t("review.toast.cancel"));
          },
          function (err) { self.failed(err); }
        );
      });
    },

    sendComment: function () {
      var self = this;
      if (self.busy) return;
      self.cErrs = {};
      self.cGeneral = [];
      if (!self.commentText.trim() && !self.cFiles.length) { self.cErrs = { text: i18n.t("errors.comment_empty") }; return; }
      var form = new FormData();
      form.append("text", self.commentText);
      self.cFiles.forEach(function (f) { form.append("files", f); });
      self.busy = true;
      api.upload(self.url() + "/comments", form).then(
        function (t) {
          self.busy = false;
          self.render(t);
          Alpine.store("toast").show(i18n.t("review.toast.comment"));
        },
        function (err) {
          if (err.status === 409 || !(err.errors && err.errors.length)) { self.failed(err); return; }
          self.busy = false;
          var r = rv.formErrors(err, ["text", "files"]);
          self.cErrs = r.fields;
          self.cGeneral = r.general;
        }
      );
    },

    // ---- Manager: replace a reviewer who has not decided -------------------------------------------
    openReplace: function (a) {
      this.replaceFor = a.id;
      this.replaceQ = "";
      this.replaceResults = [];
      this.replaceSearched = false;
      this.replaceError = "";
      this.searchReplace(a);
    },
    searchReplace: function (a) {
      var self = this;
      if (!a) a = self.t.steps.reduce(function (acc, s) { return acc.concat(s.assignments); }, []).filter(function (x) { return x.id === self.replaceFor; })[0];
      var step = self.t.steps.filter(function (s) { return s.assignments.some(function (x) { return x.id === self.replaceFor; }); })[0];
      var taken = step ? step.assignments.map(function (x) { return x.reviewer.id; }) : [];
      if (step) step.assignments.forEach(function (x) { if (x.decided_by) taken.push(x.decided_by.id); }); // already used their one vote
      taken.push(self.t.submitter.id);
      return api.get("/reviews/people", { q: self.replaceQ.trim() }).then(function (list) {
        self.replaceResults = list.filter(function (p) { return taken.indexOf(p.id) < 0; });
        self.replaceSearched = true;
      }, function () {});
    },
    replaceWith: function (a, p) {
      var self = this;
      if (self.busy) return;
      self.replaceError = "";
      self.busy = true;
      api.post(self.url() + "/assignments/" + a.id + "/replace", { user_id: p.id }).then(
        function (t) {
          self.busy = false;
          self.render(t);
          Alpine.store("toast").show(i18n.t("review.toast.replace"));
        },
        function (err) {
          if (err.status === 400) { self.busy = false; self.replaceError = errorText(err); return; }
          self.failed(err);
        }
      );
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("reviewRequestPage", reviewRequestPage); });

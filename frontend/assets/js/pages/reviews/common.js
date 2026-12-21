/*
 * Helpers shared by the review pages (window.rv).
 * Loaded before the page script.
 */
(function () {
  "use strict";

  var MAX_STEPS = 10;

  var rv = {
    // What the file inputs accept (camera/gallery on phones).
    ACCEPT: "image/*,.pdf,.doc,.docx,.xls,.xlsx",

    params: function () {
      var out = {};
      new URLSearchParams(location.search).forEach(function (v, k) { if (!(k in out)) out[k] = v; });
      return out;
    },

    level: function () { return Alpine.store("me").level("review"); },

    ext: function (name) {
      var m = /\.([A-Za-z0-9]{1,5})$/.exec(name || "");
      return m ? m[1] : "";
    },

    // 1234567 -> "1.2 MB"
    size: function (bytes) {
      if (bytes < 1024) return bytes + " B";
      if (bytes < 1024 * 1024) return Math.round(bytes / 102.4) / 10 + " KB";
      return Math.round(bytes / 104857.6) / 10 + " MB";
    },

    // Whole days since an ISO time (the same way the server counts them).
    daysSince: function (iso) {
      if (!iso) return 0;
      var ms = Date.now() - new Date(iso).getTime();
      return ms > 0 ? Math.floor(ms / 86400000) : 0;
    },
    // 0 -> "today", 1 -> "1 day", n -> "n days"
    days: function (n) {
      if (!n) return i18n.t("review.since_today");
      return n === 1 ? i18n.t("review.day_one") : i18n.t("review.days_n", { n: n });
    },

    // Waiting for 2+ days (the reminder threshold) gets the red colour.
    isOld: function (it) { return it.status === "in_review" && rv.daysSince(it.waiting_since) >= 2; },

    // It is my turn but my own name is not among the people it waits on: I stand in for somebody.
    isDelegate: function (it) {
      var me = Alpine.store("me").data;
      return !!(it.my_turn && me && it.waiting_on.indexOf(me.display_name) < 0);
    },

    // Events that are the flow talking, not a person: shown without the actor's name.
    isSystemEvent: function (e) {
      return ["step_started", "step_skipped", "step_passed", "finished"].indexOf(e.code) >= 0;
    },

    // Timeline sentence from code + params; the server note is shown separately.
    eventText: function (e) {
      var code = e.code, params = e.params || {};
      if (code === "comment" && params.files > 0) code = "comment_files";
      if (code === "approved" && params.on_behalf_of) code = "approved_for";
      if (code === "changes" && params.on_behalf_of) code = "changes_for";
      if (code === "rejected" && params.on_behalf_of) code = "rejected_for";
      if (code === "submitted" && !params.route) code = "submitted_custom";
      if (code === "finished") code = "finished_" + (params.outcome || "approved");
      var key = "review.event." + code;
      return i18n.has(key) ? i18n.t(key, params) : code;
    },

    // ApiError -> {fields: {name: text}, general: [text]} so forms can show errors next to the field.
    formErrors: function (err, knownFields) {
      var out = { fields: {}, general: [] };
      var list = (err && err.errors) || [];
      list.forEach(function (e) {
        var text = fieldErrorText(e);
        if (e.field && (!knownFields || knownFields.indexOf(e.field) >= 0)) {
          if (!out.fields[e.field]) out.fields[e.field] = text;
        } else if (out.general.indexOf(text) < 0) out.general.push(text);
      });
      if (!list.length) {
        // A service error without a field list: top-level code (e.g. in_past) is still a form error.
        out.general.push(errorText(err));
      }
      return out;
    },

    pickedFiles: function (input) { return input && input.files ? Array.prototype.slice.call(input.files) : []; },

    // ---- Step builder (new request with custom steps, route editor) ---------------------------
    // Added to a page component with rv.withSteps(page) (the page's own getters stay getters).
    // State: steps = [{name, rule, people: [{id, name}], group: null | {id, name}, q, results, searched, searching}]
    withSteps: function (page) {
      var mixin = rv.stepsMixin();
      Object.keys(mixin).forEach(function (k) { page[k] = mixin[k]; });
      return page;
    },
    stepsMixin: function () {
      return {
        steps: [],
        groups: [],
        maxSteps: MAX_STEPS,

        newStep: function () {
          return { name: "", rule: "all", people: [], group: null, q: "", results: [], searched: false, open: false, searching: false, _seq: 0 };
        },
        addStep: function () {
          if (this.steps.length < MAX_STEPS) this.steps.push(this.newStep());
        },
        removeStep: function (i) { this.steps.splice(i, 1); },
        moveStep: function (i, delta) {
          var j = i + delta;
          if (j < 0 || j >= this.steps.length) return;
          var s = this.steps.splice(i, 1)[0];
          this.steps.splice(j, 0, s);
        },
        loadGroups: function () {
          var self = this;
          if (rv.level() < 2) return Promise.resolve();
          return api.get("/reviews/groups").then(function (g) { self.groups = g.filter(function (x) { return x.reviewer_count > 0; }); }, function () {});
        },
        // Search people to add as reviewers of one step.
        searchPeople: function (step) {
          var seq = ++step._seq;
          var q = step.q.trim();
          step.searching = true;
          step.open = true;
          return api.get("/reviews/people", { q: q }).then(
            function (list) {
              if (seq !== step._seq) return;
              step.results = list.filter(function (p) { return !step.people.some(function (x) { return x.id === p.id; }); });
              step.searched = true;
              step.searching = false;
            },
            function () { if (seq === step._seq) { step.searching = false; } }
          );
        },
        addPerson: function (step, p) {
          if (!step.people.some(function (x) { return x.id === p.id; })) step.people.push({ id: p.id, name: p.name });
          step.results = step.results.filter(function (x) { return x.id !== p.id; });
        },
        removePerson: function (step, p) {
          step.people = step.people.filter(function (x) { return x.id !== p.id; });
        },
        pickGroup: function (step, id) {
          var g = this.groups.filter(function (x) { return String(x.id) === String(id); })[0];
          step.group = g ? { id: g.id, name: g.name } : null;
        },
        // Body for the API: [{name, rule, reviewer_ids, group_id}]
        stepsPayload: function () {
          return this.steps.map(function (s) {
            return { name: s.name.trim(), rule: s.rule, reviewer_ids: s.people.map(function (p) { return p.id; }), group_id: s.group ? s.group.id : null };
          });
        },
        // Server says "steps" is wrong without telling which one: quick local check for the obvious gaps.
        stepsProblem: function () {
          if (!this.steps.length) return "errors.required";
          for (var i = 0; i < this.steps.length; i++) {
            var s = this.steps[i];
            if (!s.name.trim()) return "errors.required";
            if (!s.people.length && !s.group) return "errors.step_no_reviewers";
          }
          return "";
        },
        // Fill the builder from RouteOut.steps.
        loadSteps: function (routeSteps) {
          var self = this;
          self.steps = routeSteps.map(function (rs) {
            var s = self.newStep();
            s.name = rs.name;
            s.rule = rs.rule;
            s.people = rs.reviewers.map(function (p) { return { id: p.id, name: p.name }; });
            s.group = rs.group ? { id: rs.group.id, name: rs.group.name } : null;
            return s;
          });
        },
      };
    },
  };

  window.rv = rv;
})();

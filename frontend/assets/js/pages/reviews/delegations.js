// "I am away": create a delegation, see what I gave and received, cancel. Managers can see everybody's.
function reviewDelegationsPage() {
  var FIELDS = ["delegate_id", "start_date", "end_date", "note", "user_id"];
  function ymd(d) { return d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2); }
  return {
    scope: "mine",
    past: false,
    list: [],
    loading: true,
    error: "",
    busy: false,
    f: { start_date: ymd(new Date()), end_date: "", note: "" },
    errs: {},
    general: [],
    delegate: null,
    delQ: "", delResults: [], delOpen: false,
    forUser: null,
    forQ: "", forResults: [], forOpen: false,
    _seq: { del: 0, for: 0 },

    init: function () {
      var self = this;
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        self.load();
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },

    get isManager() { return rv.level() >= 3; },
    get me() { return Alpine.store("me").data; },

    // In "mine" the list is split in what I gave and what I received; in "all" it is one list.
    get groups() {
      var me = this.me, list = this.list;
      if (!me) return [];
      if (this.scope === "all") return [{ key: "everyone", items: list, always: true }];
      return [
        { key: "gave", items: list.filter(function (d) { return d.user.id === me.id; }), always: true },
        { key: "got", items: list.filter(function (d) { return d.delegate.id === me.id && d.user.id !== me.id; }), always: true },
      ];
    },

    statusClass: function (s) {
      return { active: "rs-approved", upcoming: "rs-in_review", ended: "off", cancelled: "rs-cancelled" }[s] || "";
    },

    setScope: function (s) { this.scope = s; this.load(); },

    load: function () {
      var self = this;
      self.loading = true;
      self.error = "";
      return api.get("/reviews/delegations", { scope: self.scope, past: self.past ? 1 : "" }).then(
        function (list) { self.list = list; self.loading = false; },
        function (err) { self.loading = false; self.error = errorText(err); }
      );
    },

    search: function (which) {
      var self = this;
      var seq = ++self._seq[which];
      var q = (which === "del" ? self.delQ : self.forQ).trim();
      if (which === "del") self.delOpen = true; else self.forOpen = true;
      return api.get("/reviews/people", { q: q }).then(function (list) {
        if (seq !== self._seq[which]) return;
        var me = self.me;
        // Not yourself (as the delegate) - the server refuses that anyway.
        var out = which === "del" ? list.filter(function (p) { return !me || p.id !== (self.forUser ? self.forUser.id : me.id); }) : list;
        if (which === "del") self.delResults = out; else self.forResults = out;
      }, function () {});
    },

    create: function () {
      var self = this;
      if (self.busy) return;
      self.errs = {};
      self.general = [];
      var early = {};
      if (!self.delegate) early.delegate_id = i18n.t("errors.required");
      if (!self.f.start_date) early.start_date = i18n.t("errors.required");
      if (!self.f.end_date) early.end_date = i18n.t("errors.required");
      if (Object.keys(early).length) { self.errs = early; return; }
      var body = { delegate_id: self.delegate.id, start_date: self.f.start_date, end_date: self.f.end_date, note: self.f.note.trim() };
      if (self.isManager && self.forUser) body.user_id = self.forUser.id;
      self.busy = true;
      api.post("/reviews/delegations", body).then(
        function () {
          self.busy = false;
          self.delegate = null;
          self.forUser = null;
          self.f = { start_date: ymd(new Date()), end_date: "", note: "" };
          Alpine.store("toast").show(i18n.t("review.toast.delegation_created"));
          self.load();
        },
        function (err) {
          self.busy = false;
          var r = rv.formErrors(err, FIELDS);
          self.errs = r.fields;
          self.general = r.general;
        }
      );
    },

    cancel: function (d) {
      var self = this;
      if (self.busy) return;
      confirmDialog({ message: i18n.t("review.delegations.cancel_confirm"), confirm: i18n.t("review.delegations.cancel"), cancel: i18n.t("review.cancel.no") }).then(function (ok) { if (ok) doCancel(); });
      function doCancel() {
      self.busy = true;
      api.post("/reviews/delegations/" + d.id + "/cancel").then(
        function () {
          self.busy = false;
          Alpine.store("toast").show(i18n.t("review.toast.delegation_cancelled"));
          self.load();
        },
        function (err) {
          self.busy = false;
          Alpine.store("toast").show(errorText(err), "error");
          self.load();
        }
      );
      }
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("reviewDelegationsPage", reviewDelegationsPage); });

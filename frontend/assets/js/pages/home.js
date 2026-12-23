// "My work" page: everything waiting for this user, from every module.
function homePage() {
  var WELCOME_KEY = "workhub:welcome-v2";
  return {
    loading: true,
    error: "",
    sections: [],
    welcome: storage.get(WELCOME_KEY) !== "1",

    init: function () {
      var self = this;
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        // Accounts that cannot do anything on "My work" (no module at all, or view-only like the TV
        // account) go straight to a page they can use.
        var open = me.modules.filter(function (m) { return m.ready && m.path; });
        if (!open.length) { location.replace("/notifications.html?note=no_modules"); return; }
        if (!open.some(function (m) { return m.level >= 2; })) { location.replace(open[0].path); return; }
        self.loadWork();
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },

    get me() { return Alpine.store("me").data; },
    get modules() { return this.me ? this.me.modules.slice().sort(function (a, b) { return a.order - b.order; }) : []; },
    // Boxes with tone "info" are only FYI, so they are not "waiting for you".
    get total() {
      return this.sections.reduce(function (sum, s) { return sum + (s.tone !== "info" ? s.count : 0); }, 0);
    },
    get readyModules() { return this.modules.filter(function (m) { return m.ready && m.path; }); },
    // Boxes with something in them (empty boxes are noise; one friendly card shows when all are empty).
    get visibleSections() { return this.sections.filter(function (s) { return s.items.length || s.count > 0; }); },
    // A stopped machine nobody has accepted yet: shown above everything else.
    get stopped() {
      var box = this.sections.filter(function (s) { return s.module === "maintenance" && s.key === "unassigned"; })[0];
      return (box && box.items.filter(function (it) { return it.priority === 4; })[0]) || null;
    },
    // "New ..." buttons for what this person may start (USE level or more).
    get quick() {
      var me = Alpine.store("me");
      var out = [];
      if (me.level("maintenance") >= 2) out.push({ key: "repair", label: "home.report_repair", url: "/maintenance/new.html" });
      if (me.level("review") >= 2) out.push({ key: "review", label: "home.new_review", url: "/reviews/new.html" });
      if (me.level("documents") >= 2) out.push({ key: "form", label: "home.fill_form", url: "/documents/new.html" });
      return out;
    },

    loadWork: function () {
      var self = this;
      self.loading = true;
      self.error = "";
      return api.get("/me/work").then(
        function (sections) { self.sections = sections; self.loading = false; },
        function (err) { self.loading = false; self.error = errorText(err); }
      );
    },

    dismissWelcome: function () {
      storage.set(WELCOME_KEY, "1");
      this.welcome = false;
    },

    // Optional (?) explanation under key <module>.work_help.<key>
    tip: function (s) {
      var key = s.module + ".work_help." + s.key;
      return i18n.has(key) ? i18n.t(key) : "";
    },

    // Review boxes: "less than a day" / "1 day" / "3 days" since the step started.
    reviewDays: function (n) {
      if (!n) return i18n.t("review.since_today");
      return n === 1 ? i18n.t("review.day_one") : i18n.t("review.days_n", { n: n });
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("homePage", homePage); });

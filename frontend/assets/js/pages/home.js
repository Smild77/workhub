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
        if (me) self.loadWork();
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },

    get me() { return Alpine.store("me").data; },
    get modules() { return this.me ? this.me.modules.slice().sort(function (a, b) { return a.order - b.order; }) : []; },
    // Boxes with tone "info" are only FYI, so they are not "waiting for you".
    get total() {
      return this.sections.reduce(function (sum, s) { return sum + (s.tone !== "info" ? s.count : 0); }, 0);
    },
    get canReport() { return Alpine.store("me").level("maintenance") >= 2; },
    get reportUrl() {
      var m = this.modules.filter(function (x) { return x.key === "maintenance"; })[0];
      return m && m.path ? m.path + "new.html" : "#";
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

    // "today" / "3 days" for open tickets, the report date for finished ones.
    age: function (it) {
      if (!it.is_active) return fmt.date(it.created_at);
      return it.age_days === 0 ? i18n.t("common.today") : i18n.t("maintenance.age_days", { n: it.age_days });
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("homePage", homePage); });

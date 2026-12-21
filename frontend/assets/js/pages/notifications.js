// Notification list with pagination (25 per page).
function notificationsPage() {
  return {
    items: [],
    page: 1,
    pages: 1,
    loading: true,
    busy: false,
    error: "",

    noModules: new URLSearchParams(location.search).get("note") === "no_modules",

    init: function () {
      var self = this;
      Alpine.store("me").load().then(function (me) {
        if (me) self.load();
      });
    },

    load: function () {
      var self = this;
      self.loading = true;
      self.error = "";
      return api.get("/notifications", { page: self.page, size: 25 }).then(
        function (r) {
          self.items = r.items;
          self.pages = r.pages;
          self.page = r.page;
          self.loading = false;
        },
        function (err) { self.loading = false; self.error = errorText(err); }
      );
    },

    go: function (page) {
      this.page = page;
      this.load();
      window.scrollTo(0, 0);
    },

    // Translated text from code + params; the server's message is the fallback.
    text: function (n) {
      var key = "notifications." + n.code;
      if (!(n.code && i18n.has(key))) return n.message;
      // Plain dates in params (e.g. review.delegated start/end) are shown in the user's calendar.
      var params = {};
      Object.keys(n.params || {}).forEach(function (k) {
        var v = n.params[k];
        params[k] = typeof v === "string" && /^\d{4}-\d{2}-\d{2}$/.test(v) ? fmt.date(v) : v;
      });
      return i18n.t(key, params);
    },

    // Mark as read, then go to the page the notification points to.
    open: function (n) {
      var self = this;
      if (self.busy) return;
      self.busy = true;
      api.post("/notifications/" + n.id + "/read").then(
        function (r) {
          self.busy = false;
          if (!n.is_read) {
            n.is_read = true;
            Alpine.store("bell").refresh();
          }
          if (r.url) location.href = safeUrl(r.url);
        },
        function (err) {
          self.busy = false;
          Alpine.store("toast").show(errorText(err), "error");
        }
      );
    },

    readAll: function () {
      var self = this;
      self.busy = true;
      api.post("/notifications/read-all").then(
        function () {
          self.busy = false;
          self.items.forEach(function (n) { n.is_read = true; });
          Alpine.store("bell").count = 0;
          Alpine.store("toast").show(i18n.t("notifications.all_read"));
        },
        function (err) {
          self.busy = false;
          Alpine.store("toast").show(errorText(err), "error");
        }
      );
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("notificationsPage", notificationsPage); });

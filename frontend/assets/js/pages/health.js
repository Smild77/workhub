// System health (staff only): database, disk, last backup, scheduled jobs.
function healthPage() {
  return {
    data: null,
    loading: true,
    forbidden: false,
    error: "",

    init: function () {
      var self = this;
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (!me.is_staff) {
          self.forbidden = true;
          self.loading = false;
          return;
        }
        self.load();
      });
    },

    load: function () {
      var self = this;
      self.loading = true;
      self.error = "";
      return api.get("/health").then(
        function (r) { self.data = r; self.loading = false; },
        function (err) {
          self.loading = false;
          if (err.status === 403) self.forbidden = true;
          else self.error = errorText(err);
        }
      );
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("healthPage", healthPage); });

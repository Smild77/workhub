// TV board for the technicians' room: refreshes itself every 60 seconds.
function maintBoardPage() {
  return {
    MAX: 12,
    data: null,
    error: "",
    clock: "",
    _timer: null,

    init: function () {
      var self = this;
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        self.load();
        self._timer = setInterval(function () { self.load(); }, 60000);
      }, function (err) { self.error = errorText(err); });
    },

    get columns() {
      var c = this.data ? this.data.columns : { new: [], working: [], done: [] };
      return [{ key: "new", items: c.new }, { key: "working", items: c.working }, { key: "done", items: c.done }];
    },

    load: function () {
      var self = this;
      return api.get("/maintenance/board").then(
        function (r) {
          self.data = r;
          self.error = "";
          self.clock = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Bangkok" }).format(new Date(r.generated_at));
        },
        function (err) { self.error = errorText(err); } // keep showing the last data
      );
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("maintBoardPage", maintBoardPage); });

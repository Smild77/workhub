// Printable QR sticker sheet: ?code=A&code=B, or every machine in use.
function maintQrPage() {
  return {
    cards: [],
    loading: true,
    error: "",

    init: function () {
      var self = this;
      var codes = mx.all("code");
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (!codes.length) return mx.allMachines(false);
        return Promise.all(codes.map(function (c) { return api.get("/maintenance/machines/" + encodeURIComponent(c)); }));
      }).then(function (list) {
        if (list) self.cards = list.map(function (m) { return { code: m.code, name: m.name }; });
        self.loading = false;
      }, function (err) { self.loading = false; self.error = errorText(err); });
    },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("maintQrPage", maintQrPage); });

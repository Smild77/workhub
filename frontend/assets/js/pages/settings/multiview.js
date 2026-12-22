// Side by side: 2 to 4 same-origin frames, each using the site as its own user (?as=<id>, see api.js).
function multiViewPage() {
  return {
    allowed: false,
    denied: false,
    error: "",
    q: "",
    choices: [],
    picked: [], // user objects, kept when the search changes
    start: "/",
    panes: [],
    startPages: [
      { path: "/", label: "nav.my_work" },
      { path: "/maintenance/", label: "modules.maintenance" },
      { path: "/reviews/", label: "modules.review" },
      { path: "/documents/", label: "modules.documents" },
      { path: "/notifications.html", label: "nav.all_notifications" },
    ],
    round: 0,

    init: function () {
      var self = this;
      // A page inside a pane must not open more panes.
      if (window.whFramed) { self.denied = true; return; }
      Alpine.store("me").load().then(function (me) {
        if (!me) return;
        if (!me.view_as_enabled) { self.denied = true; return; }
        self.allowed = true;
        self.search();
      });
    },

    search: function () {
      var self = this, q = self.q;
      searchViewAsUsers(q).then(
        function (users) { if (q === self.q) { self.choices = users; self.error = ""; } },
        function (err) { self.error = errorText(err); }
      );
    },

    userLabel: function (u) { return u.full_name ? u.full_name + " (" + u.username + ")" : u.username; },
    isPicked: function (u) { return this.picked.some(function (p) { return p.id === u.id; }); },
    toggle: function (u, on) {
      this.picked = this.picked.filter(function (p) { return p.id !== u.id; });
      if (on && this.picked.length < 4) this.picked.push(u);
    },

    show: function () {
      var self = this;
      if (self.picked.length < 2) return;
      var round = ++self.round;
      self.panes = self.picked.map(function (u) {
        return { key: round + ":" + u.id, id: u.id, label: self.userLabel(u), src: self.start + "?as=" + u.id };
      });
    },

    frameOf: function (button) { return button.closest(".mv-pane").querySelector("iframe"); },
    reload: function (button) { this.frameOf(button).contentWindow.location.reload(); },
    // The page the pane is on now, in a new tab, still as that user.
    openTab: function (button, pane) {
      var here = this.frameOf(button).contentWindow.location;
      var query = new URLSearchParams(here.search);
      query.set("as", pane.id);
      window.open(here.pathname + "?" + query.toString() + here.hash, "_blank", "noopener");
    },
  };
}

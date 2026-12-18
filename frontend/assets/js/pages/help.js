// Help page: the text is static (see data-lang blocks); only "my access" and the admin part need the user.
function helpPage() {
  return {
    init: function () {
      Alpine.store("me").load();
      // A link like /help.html#review points at the Thai block; in English jump to the English copy (id + "-en").
      var hash = location.hash.slice(1);
      if (hash) setTimeout(function () {
        var el = document.getElementById(i18n.lang === "en" ? hash + "-en" : hash);
        if (el) el.scrollIntoView();
      }, 300);
    },
    get me() { return Alpine.store("me").data; },
    get modules() { return this.me ? this.me.modules.slice().sort(function (a, b) { return a.order - b.order; }) : []; },
    get isStaff() { return !!(this.me && this.me.is_staff); },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("helpPage", helpPage); });

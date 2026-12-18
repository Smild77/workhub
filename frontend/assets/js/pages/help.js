// Help page: the text is static (see data-lang blocks); only "my access" and the admin part need the user.
function helpPage() {
  return {
    init: function () { Alpine.store("me").load(); },
    get me() { return Alpine.store("me").data; },
    get modules() { return this.me ? this.me.modules.slice().sort(function (a, b) { return a.order - b.order; }) : []; },
    get isStaff() { return !!(this.me && this.me.is_staff); },
  };
}
document.addEventListener("alpine:init", function () { Alpine.data("helpPage", helpPage); });

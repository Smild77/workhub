// WorkHub — tiny bits of behaviour. Everything works without JS; this only polishes.
(function () {
  "use strict";

  // Close open (?) tips and menus when tapping elsewhere.
  document.addEventListener("click", function (e) {
    document.querySelectorAll("details.tip[open], details.user-menu[open]").forEach(function (d) {
      if (!d.contains(e.target)) d.removeAttribute("open");
    });
  });

  // Prevent double submit (slow factory Wi-Fi + impatient thumbs).
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (form.dataset.noLock !== undefined) return;
    setTimeout(function () {
      form.querySelectorAll("button[type=submit], button:not([type])").forEach(function (b) {
        b.disabled = true;
      });
    }, 0);
  });

  // First-visit welcome card: hide once dismissed (per browser).
  function storageGet(key) {
    try { return window.localStorage.getItem(key); } catch (err) { return null; }
  }
  function storageSet(key, value) {
    try { window.localStorage.setItem(key, value); } catch (err) { /* private mode etc. */ }
  }
  document.querySelectorAll("[data-dismiss-key]").forEach(function (box) {
    var key = "workhub:" + box.dataset.dismissKey;
    if (storageGet(key) === "1") { box.hidden = true; return; }
    box.hidden = false;
    var btn = box.querySelector("[data-dismiss]");
    if (btn) btn.addEventListener("click", function () { storageSet(key, "1"); box.hidden = true; });
  });
})();

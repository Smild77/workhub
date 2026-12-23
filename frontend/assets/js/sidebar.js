/*
 * Side menu on screens 720px and wider: open = icons and names, closed = icons only.
 * Loaded synchronously in partials/head.html so the page has the right width on the first paint
 * (the CSP forbids inline scripts). Phones do not use it, they have the bottom tabs.
 *
 *   <html data-side="open|closed">                  what is shown now
 *   localStorage "wh-side" = "open" | "closed"      this browser's choice, wide screens only
 *
 * Below 1200px there is no room to push the page aside: the menu starts closed on every page and
 * opens on top of it, and that is not remembered.
 */
(function () {
  "use strict";

  var KEY = "wh-side";
  var root = document.documentElement;
  var wide = window.matchMedia("(min-width: 1200px)");
  var listeners = [];

  function read() {
    try { return window.localStorage.getItem(KEY); } catch (e) { return null; }
  }
  function write(value) {
    try { window.localStorage.setItem(KEY, value); } catch (e) { /* private mode */ }
  }

  function apply(open) {
    root.setAttribute("data-side", open ? "open" : "closed");
    listeners.forEach(function (fn) { fn(open); });
  }
  function start() { apply(wide.matches && read() !== "closed"); }

  window.whSide = {
    isOpen: function () { return root.getAttribute("data-side") === "open"; },
    // Open on top of the page (narrow screen) instead of next to it.
    isOver: function () { return window.whSide.isOpen() && !wide.matches; },
    toggle: function () {
      var open = !window.whSide.isOpen();
      if (wide.matches) write(open ? "open" : "closed");
      apply(open);
    },
    close: function () { apply(false); },
    onChange: function (fn) { listeners.push(fn); },
  };

  start();
  if (wide.addEventListener) wide.addEventListener("change", start);
})();

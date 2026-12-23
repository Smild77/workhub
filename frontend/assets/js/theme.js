/*
 * Theme (System | Light | Dark) and accent colour, applied before the first paint.
 * Loaded synchronously at the top of partials/head.html (the CSP forbids inline scripts).
 *
 *   localStorage "wh-theme"   = "system" | "light" | "dark"   (this browser's choice, wins)
 *   localStorage "wh-accent"  = "#rrggbb"                      (company colour, cached from /api/config)
 *   localStorage "wh-accent-own" = "#rrggbb"                   (picked in the menu for this browser, wins)
 *   <html data-theme="light|dark">  the theme that is shown now
 *   <html data-theme-pref="system|light|dark">  what the user picked
 * After /api/me answers, ui.js calls whTheme.fromProfile(me.theme): used only when this browser has
 * no choice of its own. whTheme.set() saves locally; ui.js also saves it on the profile.
 */
(function () {
  "use strict";

  var KEY = "wh-theme";
  var ACCENT_KEY = "wh-accent";
  var OWN_KEY = "wh-accent-own";
  var DEFAULT_ACCENT = "#1d7349"; // = --accent in app.css
  var MODES = ["system", "light", "dark"];
  var BAR = { light: "#f7f9f8", dark: "#101512" }; // <meta name="theme-color"> per theme (= --header)
  var root = document.documentElement;
  var media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  var listeners = [];
  var printing = null;

  function read(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }
  function write(key, value) {
    try { window.localStorage.setItem(key, value); } catch (e) { /* private mode */ }
  }

  function stored() {
    var v = read(KEY);
    return MODES.indexOf(v) >= 0 ? v : null;
  }

  function resolve(pref) {
    if (pref === "light" || pref === "dark") return pref;
    return media && media.matches ? "dark" : "light";
  }

  function apply(pref) {
    var theme = resolve(pref);
    root.setAttribute("data-theme", theme);
    root.setAttribute("data-theme-pref", pref);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", BAR[theme]);
    listeners.forEach(function (fn) { fn(pref, theme); });
  }

  function validHex(v) { return typeof v === "string" && /^#[0-9a-f]{6}$/i.test(v); }

  function showAccent() { root.style.setProperty("--accent", whTheme.accentPick() || whTheme.companyAccent()); }

  var whTheme = {
    modes: MODES,
    pref: function () { return stored() || "system"; },
    // The user picked a mode on this browser.
    set: function (pref) {
      if (MODES.indexOf(pref) < 0) pref = "system";
      write(KEY, pref);
      apply(pref);
    },
    // The next mode in the cycle System -> Light -> Dark.
    next: function () { return MODES[(MODES.indexOf(whTheme.pref()) + 1) % MODES.length]; },
    // Profile value from the server: only when this browser has no choice yet.
    fromProfile: function (pref) {
      if (stored() || MODES.indexOf(pref) < 0) return;
      write(KEY, pref);
      apply(pref);
    },
    onChange: function (fn) { listeners.push(fn); },
    setAccent: function (hex) {
      if (!validHex(hex)) return;
      write(ACCENT_KEY, hex);
      showAccent();
    },
    companyAccent: function () { var hex = read(ACCENT_KEY); return validHex(hex) ? hex : DEFAULT_ACCENT; },
    accentPick: function () { var hex = read(OWN_KEY); return validHex(hex) ? hex : ""; },
    // "" goes back to the company colour.
    pickAccent: function (hex) { write(OWN_KEY, validHex(hex) ? hex : ""); showAccent(); },
  };
  window.whTheme = whTheme;

  // Before first paint.
  apply(whTheme.pref());
  showAccent();

  // System mode follows the operating system live.
  if (media) {
    var onOs = function () { if (whTheme.pref() === "system") apply("system"); };
    if (media.addEventListener) media.addEventListener("change", onOs);
    else if (media.addListener) media.addListener(onOs);
  }

  // Other tab changed the choice.
  window.addEventListener("storage", function (e) {
    if (e.key === KEY) apply(whTheme.pref());
    if (e.key === OWN_KEY) showAccent();
  });

  // Printing is always on the light palette (also covered in CSS for browsers without these events).
  window.addEventListener("beforeprint", function () {
    printing = root.getAttribute("data-theme");
    root.setAttribute("data-theme", "light");
  });
  window.addEventListener("afterprint", function () {
    if (printing) root.setAttribute("data-theme", printing);
    printing = null;
  });
})();

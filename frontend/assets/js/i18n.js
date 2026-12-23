/*
 * WorkHub i18n (TH | EN).
 *   t("home.hello", {name: "A"})   -> translated text, {name} is replaced
 *   i18n.setLanguage("en")         -> switch language everywhere
 *   fmt.date / fmt.datetime / fmt.ago / fmt.number  -> Thai = Buddhist year, English = Gregorian
 * In HTML:  data-i18n, data-i18n-placeholder, data-i18n-title, data-i18n-aria-label,
 *           data-lang="th|en" (shows only the block for the current language)
 *           x-text="$t('key')"  (Alpine, re-renders when the language changes)
 */
(function () {
  "use strict";

  var STORAGE_KEY = "workhub:lang";
  var SUPPORTED = ["th", "en"];
  var cache = {}; // lang -> flat dictionary {"common.save": "..."}

  // Hide the page for a moment so people never see empty / untranslated text.
  document.documentElement.classList.add("i18n-wait");
  var revealTimer = setTimeout(reveal, 2000); // safety net if the JSON fails to load
  function reveal() {
    clearTimeout(revealTimer);
    document.documentElement.classList.remove("i18n-wait");
  }

  function storageGet(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }
  function storageSet(key, value) {
    try { window.localStorage.setItem(key, value); } catch (e) { /* private mode etc. */ }
  }

  // {"a": {"b": "x"}}  ->  {"a.b": "x"}
  function flatten(obj, prefix, out) {
    out = out || {};
    Object.keys(obj).forEach(function (k) {
      var key = prefix ? prefix + "." + k : k;
      if (obj[k] !== null && typeof obj[k] === "object") flatten(obj[k], key, out);
      else out[key] = String(obj[k]);
    });
    return out;
  }

  function load(lang) {
    if (cache[lang]) return Promise.resolve(cache[lang]);
    return fetch("/assets/locales/" + lang + ".json", { credentials: "same-origin" })
      .then(function (r) {
        if (!r.ok) throw new Error("locale " + lang + " " + r.status);
        return r.json();
      })
      .then(function (json) {
        cache[lang] = flatten(json);
        return cache[lang];
      });
  }

  // The translations can arrive before the browser has read the whole page. Wait for the rest,
  // or the elements further down keep their English placeholder text.
  function whenParsed() {
    if (document.readyState !== "loading") return Promise.resolve();
    return new Promise(function (resolve) {
      document.addEventListener("readystatechange", resolve, { once: true });
    });
  }

  var i18n = {
    lang: SUPPORTED.indexOf(storageGet(STORAGE_KEY)) >= 0 ? storageGet(STORAGE_KEY) : "th",
    ready: false,

    // The language to use right now. Reading the Alpine store makes Alpine
    // re-run any x-text that depends on it when the language changes.
    current: function () {
      if (window.Alpine && Alpine.store) {
        var s = Alpine.store("i18n");
        if (s) return s.lang;
      }
      return i18n.lang;
    },

    has: function (key) {
      var lang = i18n.current();
      return !!(cache[lang] && Object.prototype.hasOwnProperty.call(cache[lang], key));
    },

    t: function (key, params) {
      var lang = i18n.current();
      if (window.Alpine && Alpine.store && Alpine.store("i18n")) void Alpine.store("i18n").ready;
      var text = cache[lang] && cache[lang][key];
      if (text === undefined && cache.th) text = cache.th[key]; // fallback: Thai
      if (text === undefined) return key;
      if (params) {
        text = text.replace(/\{(\w+)\}/g, function (m, name) {
          return params[name] === undefined || params[name] === null ? "" : params[name];
        });
      }
      return text;
    },

    applyI18n: function (root) {
      root = root || document;
      var lang = i18n.lang;
      var map = [
        ["data-i18n", "textContent"],
        ["data-i18n-placeholder", "placeholder"],
        ["data-i18n-title", "title"],
        ["data-i18n-aria-label", "aria-label"],
      ];
      map.forEach(function (pair) {
        root.querySelectorAll("[" + pair[0] + "]").forEach(function (el) {
          var text = i18n.t(el.getAttribute(pair[0]));
          if (pair[1] === "textContent") el.textContent = text;
          else el.setAttribute(pair[1], text);
        });
      });
      root.querySelectorAll("[data-lang]").forEach(function (el) {
        el.hidden = el.getAttribute("data-lang") !== lang;
      });
    },

    // opts.persist === false: do not send it to the server (used when the server told us).
    setLanguage: function (lang, opts) {
      if (SUPPORTED.indexOf(lang) < 0) lang = "th";
      var persist = !(opts && opts.persist === false);
      var wanted = Promise.all([load(lang), lang === "th" ? null : load("th")]);
      return wanted
        .catch(function () { /* keep going with whatever we have */ })
        .then(whenParsed)
        .then(function () {
          i18n.lang = lang;
          i18n.ready = true;
          document.documentElement.lang = lang;
          storageSet(STORAGE_KEY, lang);
          if (window.Alpine && Alpine.store && Alpine.store("i18n")) {
            Alpine.store("i18n").lang = lang;
            Alpine.store("i18n").ready = true;
          }
          i18n.applyI18n(document);
          reveal();
          if (persist && window.Alpine && Alpine.store("me") && Alpine.store("me").data) {
            return api.put("/me/language", { language: lang }).catch(function () { /* not critical */ });
          }
        });
    },
  };

  // ---- Date and number formatting -----------------------------------------------
  var TZ = "Asia/Bangkok";
  function locale() { return i18n.current() === "en" ? "en-GB" : "th-TH-u-ca-buddhist"; }
  function toDate(v) {
    if (!v) return null;
    var d = v instanceof Date ? v : new Date(v);
    return isNaN(d.getTime()) ? null : d;
  }
  var fmt = {
    // "18 ธ.ค. 2569"  /  "18 Dec 2026"
    date: function (v) {
      var d = toDate(v);
      if (!d) return "";
      return new Intl.DateTimeFormat(locale(), { day: "numeric", month: "short", year: "numeric", timeZone: TZ }).format(d);
    },
    datetime: function (v) {
      var d = toDate(v);
      if (!d) return "";
      return new Intl.DateTimeFormat(locale(), {
        day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: TZ,
      }).format(d);
    },
    // "just now", "5 minutes ago", "3 hours ago", "2 days ago"; older than 30 days -> the date
    ago: function (v) {
      var d = toDate(v);
      if (!d) return "";
      var seconds = Math.round((Date.now() - d.getTime()) / 1000);
      if (seconds < 60) return i18n.t("common.just_now");
      var rtf = new Intl.RelativeTimeFormat(i18n.current() === "en" ? "en" : "th", { numeric: "auto" });
      if (seconds < 3600) return rtf.format(-Math.floor(seconds / 60), "minute");
      if (seconds < 86400) return rtf.format(-Math.floor(seconds / 3600), "hour");
      if (seconds < 30 * 86400) return rtf.format(-Math.floor(seconds / 86400), "day");
      return fmt.date(d);
    },
    number: function (n) {
      return new Intl.NumberFormat(i18n.current() === "en" ? "en-GB" : "th-TH").format(n);
    },
  };

  window.i18n = i18n;
  window.t = i18n.t;
  window.applyI18n = i18n.applyI18n;
  window.setLanguage = i18n.setLanguage;
  window.fmt = fmt;

  // Alpine: shared language state and the $t magic.
  document.addEventListener("alpine:init", function () {
    Alpine.store("i18n", { lang: i18n.lang, ready: i18n.ready });
    Alpine.magic("t", function () { return i18n.t; });
    Alpine.magic("fmt", function () { return fmt; });
  });

  // First load: the language we remember on this device. ui.js switches to the
  // account language after /api/me is known.
  i18n.setLanguage(i18n.lang, { persist: false });

  // Static texts inside parts that appear later are not covered by applyI18n;
  // use $t() in Alpine templates for those.
})();

/*
 * Helpers shared by the maintenance pages (window.mx).
 * Loaded before the page script.
 */
(function () {
  "use strict";

  var mx = {
    // What the file inputs accept (camera/gallery on phones; "capture" is NOT forced).
    ACCEPT: "image/*,.pdf,.doc,.docx,.xls,.xlsx",

    // First value of every query-string parameter.
    params: function () {
      var out = {};
      new URLSearchParams(location.search).forEach(function (v, k) { if (!(k in out)) out[k] = v; });
      return out;
    },
    all: function (name) { return new URLSearchParams(location.search).getAll(name); },

    level: function () { return Alpine.store("me").level("maintenance"); },

    // "today" / "3 days" for tickets still being worked on, the report date for finished ones.
    age: function (it) {
      if (!it.is_active) return fmt.date(it.created_at);
      return it.age_days === 0 ? i18n.t("common.today") : i18n.t("maintenance.age_days", { n: it.age_days });
    },

    // The due date the way people say it: "5 days late", "today", "tomorrow", else the date.
    due: function (it) {
      if (!it.due_date) return i18n.t("maintenance.no_due");
      if (!it.is_active) return fmt.date(it.due_date);
      var today = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Bangkok" }).format(new Date());
      var left = Math.round((Date.parse(it.due_date) - Date.parse(today)) / 86400000);
      if (left < 0) return i18n.t("maintenance.days_late", { n: -left });
      return left === 0 ? i18n.t("maintenance.today") : left === 1 ? i18n.t("maintenance.tomorrow") : fmt.date(it.due_date);
    },

    // File extension for the tile of a non-image file.
    ext: function (name) {
      var m = /\.([A-Za-z0-9]{1,5})$/.exec(name || "");
      return m ? m[1] : "";
    },

    // Timeline sentence for one event: translated from code + params, the server text as fallback.
    eventText: function (e) {
      var code = e.code, params = e.params || {};
      if (code === "comment" && params.files > 0) code = "comment_files";
      if ((code === "verify" || code === "reject") && params.on_behalf_of) code += "_for"; // a manager acted for the reporter
      var key = "maintenance.event." + code;
      if (!e.code || !i18n.has(key)) return e.text || "";
      var p = {};
      Object.keys(params).forEach(function (k) { p[k] = params[k]; });
      if (Array.isArray(params.fields)) {
        p.fields = params.fields.map(function (f) {
          var fk = "maintenance.field." + f;
          return i18n.has(fk) ? i18n.t(fk) : f;
        }).join(", ");
      }
      return i18n.t(key, p);
    },

    // ApiError -> {fields: {name: text}, general: [text]} so forms can show errors next to the field.
    formErrors: function (err, knownFields) {
      var out = { fields: {}, general: [] };
      var list = (err && err.errors) || [];
      list.forEach(function (e) {
        var text = fieldErrorText(e);
        if (e.field && (!knownFields || knownFields.indexOf(e.field) >= 0)) {
          if (!out.fields[e.field]) out.fields[e.field] = text;
        } else if (out.general.indexOf(text) < 0) out.general.push(text);
      });
      if (!list.length) out.general.push(errorText(err));
      return out;
    },

    // All machines (the API pages at 100). Used by the select boxes.
    allMachines: function (includeInactive) {
      var items = [];
      function next(page) {
        return api.get("/maintenance/machines", { inactive: includeInactive ? 1 : 0, page: page, size: 100 }).then(function (r) {
          items = items.concat(r.items);
          return r.page < r.pages && page < 20 ? next(page + 1) : items;
        });
      }
      return next(1);
    },

    // Chosen <input type=file> files as an array.
    pickedFiles: function (input) { return input && input.files ? Array.prototype.slice.call(input.files) : []; },
  };

  window.mx = mx;
})();

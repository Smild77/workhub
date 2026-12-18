/*
 * Helpers shared by the document pages (window.dc). Loaded before the page script.
 * The baht-text and the sum rules below are a port of documents/templating/bahttext.py and
 * documents/templating/values.py: keep them identical (the same rounding, the same words).
 */
(function () {
  "use strict";

  var TZ = "Asia/Bangkok";
  var DIGITS = ["ศูนย์", "หนึ่ง", "สอง", "สาม", "สี่", "ห้า", "หก", "เจ็ด", "แปด", "เก้า"];
  var PLACES = ["", "สิบ", "ร้อย", "พัน", "หมื่น", "แสน"];
  var MILLION = "ล้าน";
  var MAX_ABS = 1000000000000n; // 10 ** 12, as to_decimal() in values.py

  // ---- Exact numbers, no floats (the server uses Decimal) ------------------------------------
  function parts(text) {
    if (text === null || text === undefined) return null;
    var m = /^([+-]?)(\d+)(?:\.(\d*))?$/.exec(String(text).trim().replace(/,/g, ""));
    if (!m) return null;
    if (BigInt(m[2]) >= MAX_ABS) return null;
    return { neg: m[1] === "-", whole: BigInt(m[2]), frac: m[3] || "" };
  }

  // Money: "1,250.505" -> 125051n (satang, rounded half up from the typed digits) or null
  function toCents(text) {
    var p = parts(text);
    if (!p) return null;
    var frac = p.frac + "000";
    var cents = p.whole * 100n + BigInt(frac.slice(0, 2));
    if (frac.charAt(2) >= "5") cents += 1n;
    return p.neg ? -cents : cents;
  }

  // Plain numbers keep up to 6 decimals (canonical_number): -> millionths or null
  function toMicro(text) {
    var p = parts(text);
    if (!p) return null;
    var frac = p.frac + "0000000";
    var micro = p.whole * 1000000n + BigInt(frac.slice(0, 6));
    if (frac.charAt(6) >= "5") micro += 1n;
    return p.neg ? -micro : micro;
  }

  function withCommas(bigText) { return bigText.replace(/\B(?=(\d{3})+(?!\d))/g, ","); }

  function centsText(cents, commas) {
    var neg = cents < 0n;
    if (neg) cents = -cents;
    var whole = (cents / 100n).toString();
    var rest = (cents % 100n).toString();
    return (neg ? "-" : "") + (commas ? withCommas(whole) : whole) + "." + (rest.length < 2 ? "0" + rest : rest);
  }

  // "1250" -> "1,250.00" ("" when it is not a number)
  function money(text) {
    var cents = toCents(text);
    return cents === null ? "" : centsText(cents, true);
  }

  // number fields: 1250 -> "1,250"; 2.5 -> "2.5"
  function plainNumber(text) {
    var micro = toMicro(text);
    if (micro === null) return "";
    var neg = micro < 0n;
    if (neg) micro = -micro;
    var frac = ("000000" + (micro % 1000000n).toString()).slice(-6).replace(/0+$/, "");
    return (neg ? "-" : "") + withCommas((micro / 1000000n).toString()) + (frac ? "." + frac : "");
  }

  // ---- Baht text (bahttext.py) ----------------------------------------------------------
  function group(n, hasHigher) {
    var digits = String(n);
    var out = [];
    for (var i = 0; i < digits.length; i++) {
      var d = parseInt(digits.charAt(i), 10);
      var place = digits.length - i - 1;
      if (d === 0) continue;
      if (place === 0) out.push(d === 1 && (digits.length > 1 || hasHigher) ? "เอ็ด" : DIGITS[d]);
      else if (place === 1) out.push(d === 1 ? "สิบ" : d === 2 ? "ยี่สิบ" : DIGITS[d] + "สิบ");
      else out.push(DIGITS[d] + PLACES[place]);
    }
    return out.join("");
  }

  function integerWords(n) { // n: BigInt >= 0
    if (n === 0n) return DIGITS[0];
    var groups = [];
    while (n > 0n) {
      groups.push(Number(n % 1000000n));
      n = n / 1000000n;
    }
    groups.reverse();
    var out = [];
    groups.forEach(function (g, i) {
      if (g) out.push(group(g, i > 0));
      if (i < groups.length - 1) out.push(MILLION);
    });
    return out.join("");
  }

  // Thai words for an amount ("" when blank, not a number or negative)
  function bahtText(text) {
    var total = toCents(text);
    if (total === null || total < 0n) return "";
    var baht = total / 100n;
    var satang = total % 100n;
    if (satang === 0n) return integerWords(baht) + "บาทถ้วน";
    var satangWords = integerWords(satang) + "สตางค์";
    if (baht === 0n) return satangWords;
    return integerWords(baht) + "บาท" + satangWords;
  }

  // sum(base) = base + base_1 + ... over number/money fields, blank counts as 0 (compute_sums).
  // `values` = {name: text}. Returns {sumFieldName: "1365.50"}.
  function computeSums(fields, values) {
    var sums = {};
    fields.forEach(function (spec) {
      if (spec.type !== "sum") return;
      var base = spec.options[0];
      var re = new RegExp("^" + base.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "_\\d+$");
      var micro = 0n;
      fields.forEach(function (o) {
        if ((o.type !== "number" && o.type !== "money") || !(o.name === base || re.test(o.name))) return;
        if (o.type === "money") {
          var c = toCents(values[o.name]);
          if (c !== null) micro += c * 10000n; // a stored money value is already in whole satang
        } else {
          var m = toMicro(values[o.name]);
          if (m !== null) micro += m;
        }
      });
      sums[spec.name] = centsText((micro + 5000n) / 10000n, false); // money(): half up
    });
    return sums;
  }

  // ---- Dates (plain YYYY-MM-DD, in the factory's time zone) -------------------------------
  function todayIso() {
    return new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
  }
  function isoToUtc(iso) { var p = iso.split("-"); return Date.UTC(+p[0], +p[1] - 1, +p[2]); }
  function addDays(iso, n) { return new Date(isoToUtc(iso) + n * 86400000).toISOString().slice(0, 10); }
  function weekStart(iso) { // Monday
    var dow = new Date(isoToUtc(iso)).getUTCDay(); // 0 = Sunday
    return addDays(iso, -((dow + 6) % 7));
  }
  function monthStart(iso) { return iso.slice(0, 8) + "01"; }

  var dc = {
    STATUSES: ["draft", "in_review", "changes", "approved", "rejected", "cancelled", "done"],
    TYPES: ["text", "longtext", "number", "money", "date", "select", "check", "sum"],

    bahtText: bahtText,
    money: money,
    plainNumber: plainNumber,
    computeSums: computeSums,
    todayIso: todayIso,
    addDays: addDays,
    weekStart: weekStart,
    monthStart: monthStart,
    isNumber: function (text) { return toMicro(text) !== null; },

    params: function () {
      var out = {};
      new URLSearchParams(location.search).forEach(function (v, k) { if (!(k in out)) out[k] = v; });
      return out;
    },
    level: function () { return Alpine.store("me").level("documents"); },

    // "วันนี้" / "เมื่อวาน" / "17 ธ.ค. 2569" for a plain date
    dayLabel: function (iso) {
      var today = todayIso();
      if (iso === today) return i18n.t("common.today");
      if (iso === addDays(today, -1)) return i18n.t("documents.yesterday");
      return fmt.date(iso);
    },
    // Whole days since an ISO time (the same way the server counts them)
    daysSince: function (iso) {
      if (!iso) return 0;
      var ms = Date.now() - new Date(iso).getTime();
      return ms > 0 ? Math.floor(ms / 86400000) : 0;
    },
    days: function (n) {
      if (!n) return i18n.t("review.since_today");
      return n === 1 ? i18n.t("review.day_one") : i18n.t("review.days_n", { n: n });
    },

    // Money from the API ("1250.00") for the screen
    amount: function (a) { return a === null || a === undefined || a === "" ? "" : money(a); },

    // The label to show for a field: what the manager set, else its name
    label: function (f) { return f.label || f.name; },

    kindName: function (kind) { return kind === "xlsx" ? "Excel" : "Word"; },

    // Fields in template order as blocks:
    //   {type: "field", f}  or  {type: "table", id, columns: [{key, label, type, ...}], rows: [{row, cells: {column: field}}]}
    // A table = the fields with the same row_group ("t1", ...).
    layout: function (fields) {
      var sorted = fields.slice().sort(function (a, b) { return a.order - b.order; });
      var blocks = [];
      var tables = {};
      sorted.forEach(function (f) {
        if (!f.row_group) { blocks.push({ type: "field", f: f }); return; }
        var t = tables[f.row_group];
        if (!t) {
          t = tables[f.row_group] = { type: "table", id: f.row_group, columns: [], rows: [], cols: {}, rowsByNo: {} };
          blocks.push(t);
        }
        var col = t.cols[f.column];
        if (!col) {
          col = t.cols[f.column] = { key: f.column, label: dc.label(f) === f.name ? f.column : dc.label(f), type: f.type, options: f.options };
          t.columns.push(col);
        }
        var row = t.rowsByNo[f.row];
        if (!row) { row = t.rowsByNo[f.row] = { row: f.row, cells: {} }; t.rows.push(row); }
        row.cells[f.column] = f;
      });
      return blocks;
    },

    // ApiError -> {fields: {name: text}, general: [text]}. A field "data.x" becomes "x".
    formErrors: function (err) {
      var out = { fields: {}, general: [] };
      var list = (err && err.errors) || [];
      list.forEach(function (e) {
        var text = fieldErrorText(e);
        var field = e.field ? String(e.field).replace(/^data\./, "") : "";
        if (field) { if (!out.fields[field]) out.fields[field] = text; }
        else if (out.general.indexOf(text) < 0) out.general.push(text);
      });
      if (!list.length) out.general.push(errorText(err));
      return out;
    },

    // Hand a file answered by api.download() to the browser
    saveFile: function (res, fallbackName) {
      var url = URL.createObjectURL(res.blob);
      var a = document.createElement("a");
      a.href = url;
      a.download = res.filename || fallbackName || "document";
      document.body.appendChild(a);
      a.click();
      setTimeout(function () { URL.revokeObjectURL(url); a.remove(); }, 1000);
    },

    downloadDocument: function (number) {
      return api.download("/documents/documents/" + encodeURIComponent(number) + "/file").then(
        function (res) { dc.saveFile(res, number); return true; },
        function (err) { Alpine.store("toast").show(errorText(err), "error"); return false; }
      );
    },

    // Timeline sentence from code + params
    eventText: function (e) {
      var code = e.code;
      if (code === "submitted" && !(e.params && e.params.review)) code = "submitted_plain";
      var key = "documents.event." + code;
      return i18n.has(key) ? i18n.t(key, e.params || {}) : code;
    },

    // A stored value as shown on the document page
    showValue: function (f, value) {
      if (f.type === "check") return value ? "\u2611" : "\u2610";
      if (value === "" || value === null || value === undefined) return "";
      if (f.type === "money" || f.type === "sum") return money(value);
      if (f.type === "number") return plainNumber(value);
      if (f.type === "date") return fmt.date(value);
      return String(value);
    },
  };

  window.dc = dc;
})();

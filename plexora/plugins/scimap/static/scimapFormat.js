// How the notebook writes a number for people to read.
//
// A count is short where it is glanced at (25K, 350K, 1.2M) and exact where it
// is studied: `countNode` puts the short form on the page and the exact one in
// a tooltip, so nothing is lost. A pixel size reads "0.32 µm/px" however many
// digits the record stores; the record itself is never rounded.
window.ScimapFormat = (function () {
    "use strict";

    const exactFormat = new Intl.NumberFormat("en-US");

    /** 1,234,567 -- the whole number, with separators. */
    function exact(value) {
        if (value === null || value === undefined || value === "" || !isFinite(Number(value))) return "—";
        return exactFormat.format(Number(value));
    }

    // One decimal while it says something (1.2M, 12K), none once the number
    // has three digits before the point (350K): the short form is for reading
    // at a glance, and "350.4K" is not.
    function scaled(v, unit) {
        const digits = v < 10 ? 1 : 0;
        const text = v.toFixed(digits).replace(/\.0$/, "");
        return text + unit;
    }

    /** 950, 25K, 350K, 1.2M, 3.4B. Below 10,000 the exact number is short enough. */
    function count(value) {
        if (value === null || value === undefined || value === "" || !isFinite(Number(value))) return "—";
        const v = Number(value);
        const a = Math.abs(v);
        const sign = v < 0 ? "-" : "";
        if (a < 10000) return exactFormat.format(v);
        if (a < 999500) return sign + scaled(a / 1000, "K");
        if (a < 999500000) return sign + scaled(a / 1e6, "M");
        return sign + scaled(a / 1e9, "B");
    }

    /** At most three digits, for counts read side by side in a table: 999, 1K, 1.5K, 10K, 212K, 1.2M, 12M.
     *  Rounded first, then shortened, so 9,950 is 10K (never 9.9K or "10.0K") and 999,600 is 1M. */
    function short(value) {
        if (value === null || value === undefined || value === "" || !isFinite(Number(value))) return "—";
        const v = Number(value);
        const a = Math.abs(v);
        const sign = v < 0 ? "-" : "";
        if (Math.round(a) < 1000) return sign + String(Math.round(a));
        const units = [[1e3, "K"], [1e6, "M"], [1e9, "B"]];
        for (let i = 0; i < units.length; i += 1) {
            const x = a / units[i][0];
            const t = x < 10 ? Math.round(x * 10) / 10 : Math.round(x);
            if (t >= 1000 && i < units.length - 1) continue;
            return sign + (t < 10 ? t.toFixed(1).replace(/\.0$/, "") : String(t)) + units[i][1];
        }
        return sign + String(Math.round(a));
    }

    /** `short` on the page, the exact count on hover (core's tooltip). */
    function shortNode(value, options) {
        const o = options || {};
        const span = document.createElement("span");
        span.className = "sm-count" + (o.className ? " " + o.className : "");
        span.textContent = short(value);
        if (exact(value) !== short(value)) span.setAttribute("data-tooltip", exact(value) + (o.noun ? " " + o.noun : ""));
        return span;
    }

    /** `count` with a noun: "25K cells", "1 image", "4 images". */
    function counted(value, one, many) {
        const n = Number(value);
        return count(value) + " " + (n === 1 ? one : (many || one + "s"));
    }

    /** A span showing the short count, the exact one on hover (core's tooltip). */
    function countNode(value, noun, options) {
        const o = options || {};
        const span = document.createElement("span");
        span.className = "sm-count" + (o.className ? " " + o.className : "");
        const plural = noun ? (Number(value) === 1 ? noun : (o.plural || noun + "s")) : "";
        span.textContent = count(value) + (plural ? " " + plural : "");
        if (exact(value) !== count(value)) span.setAttribute("data-tooltip", exact(value) + (plural ? " " + plural : ""));
        return span;
    }

    /** 0.32 µm/px from whatever the record stores (0.3245000001, "0.325"). */
    function pixel(value) {
        const v = Number(value);
        if (!isFinite(v) || v <= 0) return "";
        const digits = v >= 10 ? 1 : v >= 1 ? 2 : v >= 0.1 ? 2 : 3;
        return String(Number(v.toFixed(digits))) + " µm/px";
    }

    /** 1:24, 12:05, 1:02:10 -- a running clock. */
    function clock(seconds) {
        const total = Math.max(0, Math.floor(Number(seconds) || 0));
        const hours = Math.floor(total / 3600);
        const m = Math.floor((total % 3600) / 60);
        const s = total % 60;
        return (hours ? hours + ":" + String(m).padStart(2, "0") : String(m)) + ":" + String(s).padStart(2, "0");
    }

    /** "about 2 min left", "less than a minute left", "about 1 h 10 min left". */
    function remaining(seconds) {
        const v = Math.max(0, Number(seconds) || 0);
        if (v < 45) return "less than a minute left";
        const minutes = Math.round(v / 60);
        if (minutes < 60) return "about " + minutes + " min left";
        const hours = Math.floor(minutes / 60);
        const rest = minutes % 60;
        return "about " + hours + " h" + (rest ? " " + rest + " min" : "") + " left";
    }

    return { exact, count, short, shortNode, counted, countNode, pixel, clock, remaining };
})();

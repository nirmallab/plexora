// What the page still does with numbers itself: a category's colour where
// SCIMAP Pro's figure is not the thing drawing it (a table's swatch), and the
// CSV and file downloads. Every plot is SCIMAP Pro's (scimapFigures.js).
window.ScimapPlots = (function () {
    "use strict";

    // SCIMAP Pro's palettes (pl/_theme.py), each shade 3:1 on white and on
    // dark (WP35). Used only when a column arrives without its colours; the
    // server sends those (the notebook's map) and this palette (setPalette).
    let palette = ["#0072B2", "#C68800", "#009E73", "#CC79A7", "#4A9CCB", "#D55E00", "#9F9728", "#606060"];

    function setPalette(colors) {
        if (Array.isArray(colors) && colors.length) palette = colors.slice();
    }

    function color(i) {
        return palette[((i % palette.length) + palette.length) % palette.length];
    }

    function download(name, blob) {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = name;
        document.body.appendChild(a);
        a.click();
        setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
    }

    function csv(name, header, rows) {
        const esc = (v) => {
            let s = v === null || v === undefined ? "" : String(v);
            // A text cell starting = + - @ is a formula to a spreadsheet: a category named "=HYPERLINK(...)"
            // ran. Numbers (a negative log ratio) are left as numbers.
            if (typeof v !== "number" && /^[=+\-@\t\r]/.test(s) && !/^-?\d/.test(s)) s = "'" + s;
            return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
        };
        const text = [header.map(esc).join(",")].concat(rows.map((r) => r.map(esc).join(","))).join("\r\n");
        // The byte-order mark: Excel otherwise reads µm and other non-ASCII names as Latin-1.
        download(name, new Blob(["\ufeff" + text], { type: "text/csv;charset=utf-8" }));
    }

    return { setPalette, color, csv, download };
})();

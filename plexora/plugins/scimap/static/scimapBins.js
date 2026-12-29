// SCIMAP notebook: the bins of a plot that counts by distance (Spatial distance's Within distance).
//
// One small card, opened from the plot's bar or the sidebar's Bins row: equal steps up to a distance, or the person's
// own edges ("10, 20, 50, 100"). It sets three settings at once: `reach` and `bin_count`, or `band_edges`.
//
// ScimapBins.text(control, get) -> "10 bins to 100 µm"
// ScimapBins.open(anchor, { control, get(key), set(patch), reanchor })
window.ScimapBins = (function () {
    "use strict";

    const { h } = window.ScimapDom;
    const U = () => window.ScimapUi;
    const tidy = (v) => String(Number(Number(v).toPrecision(6)));
    /** An edge as it is read: two decimals at most, three figures under 1 ("9.43", "0.333"). */
    const said = (v) => String(Math.abs(v) >= 1 ? Math.round(v * 100) / 100 : Number(Number(v).toPrecision(3)));

    /** The edges in a typed text: positive, ascending, each once. `bad` is the first thing that is not one. */
    function parse(text) {
        const parts = String(Array.isArray(text) ? text.join(",") : text || "").split(/[\s,;]+/).filter(Boolean);
        const bad = parts.find((x) => !(Number(x) > 0 && Number.isFinite(Number(x))));
        const edges = [...new Set(parts.map(Number).filter((v) => v > 0 && Number.isFinite(v)))].sort((a, b) => a - b);
        return { edges, bad };
    }

    const equal = (reach, n) => Array.from({ length: n }, (_, i) => Number(tidy((reach * (i + 1)) / n)));
    const names = (edges) => edges.map((e, i) => (i ? said(edges[i - 1]) : "0") + "–" + said(e));

    /** Whole-number edges up to `reach`, six at most: what My own starts from. */
    function whole(reach) {
        const size = 10 ** Math.floor(Math.log10(reach / 6)), k = [1, 2, 5, 10, 20].find((v) => reach / (size * v) <= 6 + 1e-6);
        const step = reach >= 3 ? Math.max(1, size * k) : size * k, n = Math.max(1, Math.ceil(reach / step - 1e-6));
        return equal(step * n, n);
    }

    function text(c, get) {
        const own = c.own ? parse(get("band_edges")).edges : [];
        const unit = " " + (c.unit || "px");
        const n = own.length || Math.round(Number(get("bin_count")) || 1);
        return n + (n === 1 ? " bin to " : " bins to ") + said(own.length ? own[n - 1] : get("reach")) + unit;
    }

    function open(anchor, o) {
        const c = o.control, unit = c.unit || "px", most = c.most || 40;
        const typed = c.own ? parse(o.get("band_edges")).edges : [];
        let mode = typed.length ? "own" : "equal";
        const start = { reach: Number(o.get("reach")) || 100, n: Math.round(Number(o.get("bin_count")) || 10) };
        const number = (label, value, step) => h("input.sm-input.is-number", { type: "number", min: step === 1 ? 1 : 0, step: step || "any", value: said(value), "aria-label": label });
        const reach = number("Within, " + unit, start.reach);
        const count = number("Bins", start.n, 1);
        const own = h("input.sm-input", { type: "text", value: (typed.length ? typed : whole(start.reach)).map(tidy).join(", "),
            "aria-label": "Where each bin ends, " + unit, placeholder: "10, 20, 50, 100", spellcheck: "false", autocomplete: "off" });
        const steps = h("div.sm-bins-row", null, h("label", null, h("span", null, "Within"), reach, h("em", null, unit)),
            h("label", null, h("span", null, "Bins"), count));
        const mine = h("div.sm-bins-row", null, h("label.is-wide", null, h("span", null, "Bins end at"), own, h("em", null, unit)));
        const preview = h("div.sm-bins-preview", { role: "status" });
        const apply = h("button.sm-btn.sm-btn-primary", { type: "button", onclick: () => done() }, "Apply");
        let float = null;

        const read = () => {
            if (mode === "own") {
                const got = parse(own.value);
                if (got.bad) return { error: "“" + got.bad + "” is not a distance above 0" };
                if (!got.edges.length) return { error: "Type where each bin ends" };
                if (got.edges.length > most) return { error: "At most " + most + " bins" };
                return { edges: got.edges, patch: { band_edges: got.edges.map(tidy).join(", ") } };
            }
            const far = Number(reach.value), n = Number(count.value);
            if (!(far > 0)) return { error: "Type a distance above 0" };
            if (!(n >= 1 && n <= most && Number.isInteger(n))) return { error: "From 1 to " + most + " bins" };
            return { edges: equal(far, n), patch: { reach: far, bin_count: n, band_edges: null } };
        };
        const paint = () => {
            steps.hidden = mode === "own";
            mine.hidden = mode !== "own";
            const got = read();
            apply.disabled = Boolean(got.error);
            preview.classList.toggle("is-error", Boolean(got.error));
            preview.textContent = "";
            if (got.error) { preview.textContent = got.error; return; }
            const all = names(got.edges);
            const shown = all.length > 12 ? all.slice(0, 10) : all;
            shown.forEach((x) => preview.append(h("span", null, x)));
            if (all.length > shown.length) preview.append(h("span", null, "…"), h("span", null, all[all.length - 1]));
        };
        const done = () => {
            const got = read();
            if (got.error) return;
            U().close(true);
            o.set(got.patch);
        };
        const seg = c.own ? U().segmented({ label: "Bins", choices: [{ value: "equal", label: "Equal steps" }, { value: "own", label: "My own" }],
            value: mode, onChange: (v) => { mode = v; paint(); if (float) float.place(); (v === "own" ? own : reach).focus(); } }) : null;
        const card = h("div.sm-bins", { role: "dialog", "aria-label": "Bins",
            onkeydown: (e) => { if (e.key === "Enter" && e.target.tagName === "INPUT") { e.preventDefault(); done(); } } },
        h("strong.sm-bins-title", null, "Bins"), seg ? seg.node : null, steps, mine, preview, h("div.sm-bins-foot", null, apply));
        [reach, count, own].forEach((x) => x.addEventListener("input", paint));
        paint();
        float = U().float(anchor, card, { width: 292, reanchor: o.reanchor });
        if (float) { const first = mode === "own" ? own : reach; first.focus(); first.select(); }
        return float;
    }

    return { text, open, parse, names, equal, whole };
})();

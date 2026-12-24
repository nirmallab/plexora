// The colour maps a continuous colour (a marker, a number) can be drawn with.
//
// One place for them: the notebook's WebGL scatter (scimapEmbed.js: a UMAP,
// a tissue map, View data's Spatial tab, the window over the tissue), the
// ROIs sheet's map (scimapRegionSheet.js) and the plot sidebar
// (scimapInspector.js) all read these stops, so a map looks the same in each.
// Each is matplotlib's own, sampled at 17 stops, and the server hands the same
// name to SCIMAP Pro's `cmap` for the download (server/views.py CMAPS), so
// the page and the figure file agree. Viridis is the default, as it is
// SCIMAP Pro's.
//
// Categorical colours are not here: a group keeps its own colour.
//
// Public: ScimapColormaps.{NAMES, DEFAULT, valid, name, label, stops, lit,
// gradient, lut, strip}
window.ScimapColormaps = (function () {
    "use strict";

    const MAPS = {
        viridis: ["#440154", "#48186a", "#472d7b", "#424086", "#3b528b", "#33638d", "#2c728e", "#26828e", "#21918c",
            "#1fa088", "#28ae80", "#3fbc73", "#5ec962", "#84d44b", "#addc30", "#d8e219", "#fde725"],
        magma: ["#000004", "#0a0822", "#1d1147", "#36106b", "#51127c", "#6a1c81", "#832681", "#9c2e7f", "#b73779",
            "#d0416f", "#e75263", "#f56b5c", "#fc8961", "#fea772", "#fec488", "#fde2a3", "#fcfdbf"],
        inferno: ["#000004", "#0b0724", "#210c4a", "#3d0965", "#57106e", "#71196e", "#8a226a", "#a32c61", "#bc3754",
            "#d24644", "#e45a31", "#f1731d", "#f98e09", "#fcac11", "#f9cb35", "#f2ea69", "#fcffa4"],
        plasma: ["#0d0887", "#310597", "#4c02a1", "#6600a7", "#7e03a8", "#9511a1", "#aa2395", "#bc3587", "#cc4778",
            "#da5a6a", "#e66c5c", "#f0804e", "#f89540", "#fdac33", "#fdc527", "#f8df25", "#f0f921"],
        cividis: ["#00224e", "#002e6a", "#1a386f", "#32436d", "#434e6c", "#535a6d", "#61656f", "#6f7073", "#7d7c78",
            "#8c8878", "#9b9476", "#aba072", "#bcae6c", "#cdbb63", "#dec958", "#f0d846", "#fee838"],
        turbo: ["#30123b", "#4040a2", "#466be3", "#4294ff", "#28bceb", "#18ddc2", "#32f298", "#6dfe62", "#a4fc3c",
            "#cdec34", "#eecf3a", "#fdac34", "#fb7e21", "#eb500e", "#d02f05", "#a91601", "#7a0403"],
        greys: ["#ffffff", "#f7f7f7", "#f0f0f0", "#e4e4e4", "#d9d9d9", "#cbcbcb", "#bdbdbd", "#a9a9a9", "#959595",
            "#848484", "#727272", "#626262", "#515151", "#3a3a3a", "#242424", "#111111", "#000000"],
        // Near to far, every distance's map (owner, 2026-12-16): red near, blue far, through purple and not
        // RdBu's white, so a middle distance stays visible on the light map. server/views.py NEARNESS_STOPS.
        nearness: ["#b2182b", "#ab233b", "#a42a49", "#9d3055", "#963461", "#90376c", "#893977", "#823a82", "#7b3a8c",
            "#744190", "#6d4894", "#654d98", "#5c539c", "#5258a0", "#465da4", "#3762a8", "#2166ac"],
    };
    // Near to far over a dark image: the same reds and blues, lighter. server/views.py NEARNESS_LIT.
    const NEARNESS_LIT = ["#ff5a5f", "#f66086", "#eb65a6", "#e068c2", "#d56bdb", "#c96ef0", "#bd71ff", "#b174ff", "#a477ff",
        "#987cff", "#8b81ff", "#7f86ff", "#728cff", "#6692ff", "#5c97ff", "#539cff", "#4ea1ff"];
    /** A map's stops as drawn over a dark image, for the map that has its own; else `stops` as they are. */
    const lit = (stops) => (stops && stops.join() === MAPS.nearness.join() ? NEARNESS_LIT : stops);
    const NAMES = Object.keys(MAPS);
    const DEFAULT = "viridis";
    const LABELS = { viridis: "Viridis", magma: "Magma", inferno: "Inferno", plasma: "Plasma", cividis: "Cividis",
        turbo: "Turbo", greys: "Greys", nearness: "Near to far" };
    const luts = new Map();

    /** `name` when it is one of the maps, else null. */
    function valid(name) {
        const key = String(name || "").toLowerCase();
        return Object.prototype.hasOwnProperty.call(MAPS, key) ? key : null;
    }

    /** `name`, or the default when it is not one of the maps. */
    function name(value) {
        return valid(value) || DEFAULT;
    }

    function label(value) {
        return LABELS[name(value)];
    }

    function stops(value) {
        return MAPS[name(value)].slice();
    }

    function gradient(value, direction) {
        return "linear-gradient(" + (direction || "90deg") + "," + MAPS[name(value)].join(",") + ")";
    }

    function rgb(hex) {
        const v = parseInt(String(hex).slice(1), 16);
        return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
    }

    /** 256 RGB triples, low to high: `lut[k * 3 + c]`. Built once per map. */
    function lut(value) {
        const key = name(value);
        if (luts.has(key)) return luts.get(key);
        const points = MAPS[key].map(rgb);
        const out = new Uint8Array(256 * 3);
        for (let i = 0; i < 256; i += 1) {
            const t = (i / 255) * (points.length - 1);
            const a = Math.min(points.length - 2, Math.floor(t));
            const f = t - a;
            for (let c = 0; c < 3; c += 1) out[i * 3 + c] = Math.round(points[a][c] + (points[a + 1][c] - points[a][c]) * f);
        }
        luts.set(key, out);
        return out;
    }

    /** A row of small gradient swatches, one per map, the chosen one ringed.
     *  `o`: {value, onChange(name), tip: the tooltip attribute ("data-tip" in
     *  the plot, "data-tooltip" on the page)}. Returns {node, set(name)};
     *  `set` never calls onChange. */
    function strip(o) {
        const opts = o || {};
        const tip = opts.tip || "data-tooltip";
        let value = name(opts.value);
        const node = document.createElement("div");
        node.className = "sm-cmap";
        node.setAttribute("role", "radiogroup");
        node.setAttribute("aria-label", "Color map");
        const buttons = NAMES.map((key) => {
            const b = document.createElement("button");
            b.type = "button";
            b.className = "sm-cmap-opt";
            b.dataset.cmap = key;
            b.setAttribute("role", "radio");
            b.setAttribute("aria-label", LABELS[key]);
            b.setAttribute(tip, LABELS[key]);
            const sw = document.createElement("span");
            sw.className = "sm-cmap-swatch";
            sw.style.background = gradient(key);
            b.append(sw);
            b.addEventListener("click", () => choose(key, true));
            node.append(b);
            return b;
        });
        node.addEventListener("keydown", (e) => {
            const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
            if (!step) return;
            e.preventDefault();
            e.stopPropagation();
            const next = NAMES[(NAMES.indexOf(value) + step + NAMES.length) % NAMES.length];
            choose(next, true);
            buttons[NAMES.indexOf(next)].focus();
        });
        function paint() {
            buttons.forEach((b) => {
                const on = b.dataset.cmap === value;
                b.classList.toggle("is-on", on);
                b.setAttribute("aria-checked", String(on));
                b.tabIndex = on ? 0 : -1;
            });
        }
        function choose(key, fire) {
            const next = name(key);
            if (next === value) return;
            value = next;
            paint();
            if (fire && typeof opts.onChange === "function") opts.onChange(value);
        }
        paint();
        return { node, set: (key) => choose(key, false), get: () => value };
    }

    return { NAMES, DEFAULT, valid, name, label, stops, lit, gradient, lut, strip };
})();

// The Advanced analysis library's diagrams: what each analysis looks at,
// drawn small (120 × 72) from its own geometry, not a stock illustration.
//
// Every diagram is cells on a tissue (a jittered grid of dots, the same seed
// each time, so a card never changes between openings), with the part the
// analysis finds drawn in the one accent. Ink is `currentColor`, so a card's
// state (blocked, not for this data) recolours its diagram from CSS alone:
// the classes below are styled in scimap.css (`.sm-dg-*`).
//
//   .sm-dg-faint   the tissue around it
//   .sm-dg-ink     cells the analysis reads
//   .sm-dg-acc     what it finds (fill)
//   .sm-dg-acc-s   what it finds (stroke)
//   .sm-dg-cold    the opposite of what it finds (hotspots' cold, away)
//   .sm-dg-zone    a tinted area
//   .sm-dg-rule    a guide line
window.ScimapDiagrams = (function () {
    "use strict";

    const W = 120;
    const H = 72;
    //: Drawn on 120 × 72, shown 120 × 60 (a card's 2:1 frame): the top and bottom 6 are margin.
    const CROP = 6;

    // A small seeded generator (mulberry32): the same picture every time.
    function rng(seed) {
        let a = seed >>> 0;
        return () => {
            a = (a + 0x6d2b79f5) >>> 0;
            let t = a;
            t = Math.imul(t ^ (t >>> 15), t | 1);
            t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
            return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
        };
    }

    // Cells on a tissue: a jittered grid, `step` apart.
    function tissue(seed, step) {
        const r = rng(seed);
        const s = step || 8;
        const out = [];
        for (let y = s / 2; y < H; y += s) {
            for (let x = s / 2; x < W; x += s) {
                out.push([x + (r() - 0.5) * s * 0.7, y + (r() - 0.5) * s * 0.7, r()]);
            }
        }
        return out;
    }

    const f1 = (v) => Math.round(v * 10) / 10;
    const dot = (p, cls, rad) => `<circle class="${cls}" cx="${f1(p[0])}" cy="${f1(p[1])}" r="${rad || 1.7}"/>`;
    const dist = (p, x, y) => Math.hypot(p[0] - x, p[1] - y);

    const DRAW = {
        // Two cell types; where both reach, the shared zone.
        proximity() {
            const cells = tissue(11);
            let out = `<ellipse class="sm-dg-zone" cx="60" cy="36" rx="15" ry="20"/>` +
                `<ellipse class="sm-dg-acc-s sm-dg-dash" cx="60" cy="36" rx="15" ry="20"/>`;
            cells.forEach((p) => {
                const a = dist(p, 46, 36) < 21 && p[2] < 0.6;
                const b = !a && dist(p, 74, 36) < 21 && p[2] > 0.35;
                out += dot(p, a ? "sm-dg-acc" : b ? "sm-dg-ink" : "sm-dg-faint", a || b ? 2 : 1.5);
            });
            return out;
        },
        // One dense patch of a single type, inside its outline.
        aggregates() {
            const cells = tissue(23);
            const inBlob = (p) => ((p[0] - 58) / 26) ** 2 + ((p[1] - 37) / 18) ** 2 + 0.25 * Math.sin(p[0] / 6) < 1;
            let out = `<path class="sm-dg-zone" d="M33 37c0-13 11-20 26-20 15 0 27 6 27 19 0 12-10 20-27 20-15 0-26-6-26-19z"/>` +
                `<path class="sm-dg-acc-s sm-dg-dash" d="M33 37c0-13 11-20 26-20 15 0 27 6 27 19 0 12-10 20-27 20-15 0-26-6-26-19z"/>`;
            cells.forEach((p) => { out += dot(p, inBlob(p) && p[2] < 0.85 ? "sm-dg-acc" : "sm-dg-faint", inBlob(p) ? 2 : 1.5); });
            // Packed tighter than the tissue around them.
            tissue(29, 8).forEach((p) => {
                const q = [p[0] + 4, p[1] + 4, p[2]];
                if (inBlob(q) && p[2] < 0.7) out += dot(q, "sm-dg-acc", 2);
            });
            return out;
        },
        // Two structures, each inside a drawn line; the odd chosen cell outside belongs to neither.
        outline() {
            const cells = tissue(31);
            const spots = [[40, 34, 21, 17], [90, 40, 14, 12]];
            const inside = (p) => spots.some((s) => ((p[0] - s[0]) / s[2]) ** 2 + ((p[1] - s[1]) / s[3]) ** 2 < 0.92);
            let out = `<path class="sm-dg-zone" d="M20 32c1-11 10-15 21-15 12 0 21 7 20 18-1 10-9 16-21 16-13 0-21-8-20-19z"/>` +
                `<path class="sm-dg-acc-s sm-dg-thick" d="M20 32c1-11 10-15 21-15 12 0 21 7 20 18-1 10-9 16-21 16-13 0-21-8-20-19z"/>` +
                `<path class="sm-dg-zone" d="M76 40c0-8 6-12 14-12s14 5 14 12-6 12-14 12-14-4-14-12z"/>` +
                `<path class="sm-dg-acc-s sm-dg-thick" d="M76 40c0-8 6-12 14-12s14 5 14 12-6 12-14 12-14-4-14-12z"/>`;
            cells.forEach((p) => {
                const on = inside(p) ? p[2] < 0.8 : p[2] < 0.06;
                out += dot(p, on ? "sm-dg-acc" : "sm-dg-faint", on ? 2 : 1.5);
            });
            return out;
        },
        // Concentrated here, sparse there.
        hotspots() {
            const cells = tissue(37);
            let out = "";
            [20, 13, 7].forEach((r) => { out += `<circle class="sm-dg-zone" cx="38" cy="30" r="${r}"/>`; });
            [17, 10].forEach((r) => { out += `<circle class="sm-dg-zone-cold" cx="88" cy="46" r="${r}"/>`; });
            cells.forEach((p) => {
                const hot = dist(p, 38, 30);
                const cold = dist(p, 88, 46);
                if (hot < 19) out += dot(p, "sm-dg-acc", 2.2 - hot / 30);
                else if (cold < 16) out += dot(p, "sm-dg-cold", 1.5);
                else out += dot(p, "sm-dg-faint", 1.5);
            });
            return out;
        },
        // A structure's edge, distance bands, and a marker falling away from it.
        gradients() {
            const cells = tissue(41);
            let out = `<path class="sm-dg-zone" d="M0 0h16c4 9-3 18 1 27s5 20 0 29 2 13-1 16H0z"/>` +
                `<path class="sm-dg-acc-s" d="M16 0c4 9-3 18 1 27s5 20 0 29 2 13-1 16"/>`;
            [38, 58, 78, 98].forEach((x) => { out += `<path class="sm-dg-rule" d="M${x} 4v64"/>`; });
            cells.forEach((p) => {
                if (p[0] < 18) return;
                out += dot(p, "sm-dg-ink", 1.5).replace("/>", ` opacity="${f1(Math.max(0.12, 0.9 - p[0] / 115))}"/>`);
            });
            out += `<path class="sm-dg-acc-s sm-dg-thick" d="M20 14C40 18 50 36 68 46s30 13 48 14"/>`;
            [[28, 15.5], [48, 27], [68, 46], [88, 54], [108, 58.5]].forEach((p) => { out += dot(p, "sm-dg-acc", 2.2); });
            return out;
        },
        // Two regions; the cells on the line between them.
        boundary() {
            const cells = tissue(53);
            const edge = (y) => 60 + 8 * Math.sin(y / 11);
            let line = "M" + f1(edge(0)) + " 0";
            for (let y = 4; y <= H; y += 4) line += "L" + f1(edge(y)) + " " + y;
            let out = `<path class="sm-dg-zone" d="${line}L${W} ${H}L${W} 0z"/>` + `<path class="sm-dg-rule" d="${line}"/>`;
            cells.forEach((p) => {
                const near = Math.abs(p[0] - edge(p[1])) < 6;
                out += near ? dot(p, "sm-dg-ink", 1.9) + `<circle class="sm-dg-acc-s" cx="${f1(p[0])}" cy="${f1(p[1])}" r="3.6"/>`
                    : dot(p, p[0] > edge(p[1]) ? "sm-dg-acc-faint" : "sm-dg-faint", 1.5);
            });
            return out;
        },
        // Two groups of patients, each patient's images nested inside it: each patient counted once.
        mixed_model() {
            const groups = [{ x: 10, base: 46, acc: false }, { x: 66, base: 30, acc: true }];
            let out = `<path class="sm-dg-rule" d="M4 63H116"/>`;
            const r = rng(61);
            groups.forEach((g) => {
                const means = [];
                for (let k = 0; k < 3; k++) {
                    const x = g.x + k * 15;
                    const m = g.base + (r() - 0.5) * 12;
                    means.push(m);
                    out += `<rect class="sm-dg-box" x="${x}" y="${f1(m - 13)}" width="11" height="26" rx="3"/>`;
                    for (let i = 0; i < 3; i++) out += dot([x + 3 + (i % 2) * 5, m + (r() - 0.5) * 16], g.acc ? "sm-dg-acc" : "sm-dg-ink", 1.6);
                    out += `<path class="${g.acc ? "sm-dg-acc-s" : "sm-dg-ink-s"}" d="M${x + 1.5} ${f1(m)}h8"/>`;
                }
                const mean = means.reduce((a, b) => a + b, 0) / means.length;
                out += `<path class="${g.acc ? "sm-dg-acc-s" : "sm-dg-ink-s"} sm-dg-thick" d="M${g.x - 3} ${f1(mean)}H${g.x + 44}"/>`;
            });
            return out;
        },
        // Each type's share against a reference: bars either side of 1×.
        // A call: what goes in, the function, what comes out.
        functions() {
            const rows = [16, 30, 44, 58];
            let out = "";
            rows.forEach((y, i) => { out += `<rect class="sm-dg-ink-bar" x="8" y="${y - 3}" width="${[24, 18, 22, 14][i]}" height="5" rx="1.5"/>`; });
            out += `<path class="sm-dg-acc-s sm-dg-thick" d="M50 18l-8 18 8 18M70 18l8 18-8 18"/>` + dot([60, 36], "sm-dg-acc", 3);
            rows.forEach((y, i) => { out += `<rect class="sm-dg-acc" x="88" y="${y - 3}" width="${[10, 24, 16, 20][i]}" height="5" rx="1.5"/>`; });
            return out;
        },
        // Two axes and a figure of one's own between them.
        custom_plot() {
            let out = `<path class="sm-dg-rule" d="M14 10v50h94"/><path class="sm-dg-acc-s sm-dg-thick" d="M20 50C36 46 40 20 58 24s20 22 46-8"/>`;
            [[26, 40], [38, 34], [48, 44], [62, 36], [74, 48], [84, 30], [96, 40]].forEach((p) => { out += dot(p, "sm-dg-ink", 2.2); });
            return out + dot([58, 24], "sm-dg-acc", 3.2);
        },
        // The cells' table, and what a script of one's own adds to it.
        python() {
            let out = `<rect class="sm-dg-zone" x="82" y="8" width="26" height="56" rx="4"/><path class="sm-dg-rule" d="M12 21h96"/>`;
            [14, 29, 41, 53].forEach((y, i) => {
                [14, 38, 60].forEach((x, k) => { out += `<rect class="${i ? "sm-dg-faint" : "sm-dg-ink-bar"}" x="${x}" y="${y - 2.5}" width="${[16, 14, 15][k] - (i * (k + 2)) % 5}" height="5" rx="1.5"/>`; });
                out += i ? dot([95, y], i === 2 ? "sm-dg-ink" : "sm-dg-acc", 3.4) : `<rect class="sm-dg-acc" x="87" y="${y - 2.5}" width="16" height="5" rx="1.5"/>`;
            });
            return out;
        },
        fold_change() {
            let out = `<path class="sm-dg-rule" d="M56 4v64"/>`;
            [[11, 40], [22, 22], [33, -14], [44, 8], [55, -30]].forEach(([y, v]) => {
                const x = v >= 0 ? 56 : 56 + v;
                out += `<rect class="${v >= 0 ? "sm-dg-acc" : "sm-dg-ink-bar"}" x="${x}" y="${y}" width="${Math.abs(v)}" height="7" rx="1.5"/>`;
            });
            return out;
        },
        // Cells whose signal gathers on one side, pointing at a target cell.
        polarization() {
            const target = [100, 36];
            let out = `<circle class="sm-dg-ink" cx="${target[0]}" cy="${target[1]}" r="8"/>`;
            [[30, 16], [22, 44], [52, 30], [56, 58], [74, 16]].forEach(([x, y], i) => {
                const away = i === 3;
                const a = Math.atan2(target[1] - y, target[0] - x) + (away ? Math.PI : 0);
                const R = 8;
                const p1 = [x + R * Math.cos(a - 1.25), y + R * Math.sin(a - 1.25)];
                const p2 = [x + R * Math.cos(a + 1.25), y + R * Math.sin(a + 1.25)];
                out += `<circle class="sm-dg-box" cx="${x}" cy="${y}" r="${R}"/>`;
                // The crescent: the cell's own rim facing the way it points, closed by a flatter arc inside.
                out += `<path class="${away ? "sm-dg-cold" : "sm-dg-acc"}" d="M${f1(p1[0])} ${f1(p1[1])}A${R} ${R} 0 0 1 ${f1(p2[0])} ${f1(p2[1])}A${R * 1.5} ${R * 1.5} 0 0 0 ${f1(p1[0])} ${f1(p1[1])}z"/>`;
                const tip = [x + 13 * Math.cos(a), y + 13 * Math.sin(a)];
                const head = (d) => [tip[0] - 3.5 * Math.cos(a + d), tip[1] - 3.5 * Math.sin(a + d)];
                const [h1, h2] = [head(0.5), head(-0.5)];
                out += `<path class="${away ? "sm-dg-cold-s" : "sm-dg-acc-s"} sm-dg-thick" d="M${x} ${y}L${f1(tip[0])} ${f1(tip[1])}M${f1(h1[0])} ${f1(h1[1])}L${f1(tip[0])} ${f1(tip[1])}L${f1(h2[0])} ${f1(h2[1])}"/>`;
            });
            return out;
        },
    };

    const kept = {};

    /** The diagram's markup: an <svg> showing 120 × 60, or "" for a name with none. */
    function svg(name) {
        if (!DRAW[name]) return "";
        if (!kept[name]) {
            kept[name] = `<svg class="sm-dg" viewBox="0 ${CROP} ${W} ${H - 2 * CROP}" preserveAspectRatio="xMidYMid slice" aria-hidden="true" focusable="false">` +
                DRAW[name]() + "</svg>";
        }
        return kept[name];
    }

    // Each analysis has its own accent, so a grid of cards reads as a set of
    // different tools at a glance. Darker shades of the muted palette the
    // figures use, each legible as 1 px strokes on the light frame.
    const ACCENT = {
        proximity: "#3a9a8c",
        aggregates: "#5560b0",
        outline: "#a8583a",
        hotspots: "#c0566e",
        gradients: "#b07d1e",
        boundary: "#2f8a4f",
        mixed_model: "#9a4a96",
        fold_change: "#3d7fb8",
        functions: "#4d6485",
        custom_plot: "#7a5c9e",
        python: "#2f7f86",
        polarization: "#c0566e",
    };
    const FALLBACK = "#5c6b82";

    /** The accent of a diagram: {color, soft, tint}, soft and tint as rgba. */
    function accent(name) {
        const hex = ACCENT[name] || FALLBACK;
        const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
        const rgba = (a) => "rgba(" + r + ", " + g + ", " + b + ", " + a + ")";
        return { color: hex, soft: rgba(0.12), tint: rgba(0.07) };
    }

    /** A <span class="sm-dg-frame"> holding the diagram. */
    function el(name) {
        const span = document.createElement("span");
        span.className = "sm-dg-frame";
        span.innerHTML = svg(name);
        return span;
    }

    return { svg, el, accent, names: Object.keys(DRAW) };
})();

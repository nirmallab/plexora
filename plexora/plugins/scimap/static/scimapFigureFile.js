// A map's download as a figure: PNG, SVG or PDF from one description of what is drawn.
//
// The Image overlay's downloads follow the view on the page (owner, 2026-12-11). The map itself -- the image,
// a density surface, the cells, the links -- is one picture, as the page draws it: as shapes a whole slide's
// million cells and their links would make a file no editor opens. What a figure is edited for is drawn as
// shapes and text, each on a layer of its own (PDF optional content, which Acrobat lists as layers; Illustrator
// opens each as its own group): the scale bar and the legend (owner, 2026-12-11).
//
// The description (`fig`), built by scimapEmbed.js `figureModel`, in CSS pixels, y down:
//   { width, height, background, layers: [{ name, clip: [x, y, w, h] | null, items: [...] }] }
// with items
//   { t: "image", x, y, w, h, canvas }                       a picture (its alpha kept)
//   { t: "dots",  xs, ys, r, color: [r, g, b], alpha }       circles of one colour, one shape per group
//   { t: "lines", segs: [x0, y0, x1, y1, ...], color, alpha, width }
//   { t: "rect",  x, y, w, h, color, alpha, stroke? }
//   { t: "text",  x, y, text, size, bold, color, align: left|center|right, baseline: top|middle|bottom }
//   { t: "ramp",  x, y, w, h, stops: ["#rrggbb", ...] }     a colour bar, left to right
//
// The PDF is written here (the page has no PDF library): Helvetica and Helvetica-Bold, the standard fonts every
// reader has, in WinAnsi encoding; pictures and the drawing deflated where the browser can compress.
window.ScimapFigureFile = (function () {
    "use strict";

    const FONT = "Helvetica, Arial, sans-serif";

    function css(c, a) {
        return "rgba(" + c[0] + "," + c[1] + "," + c[2] + "," + (a === undefined ? 1 : a) + ")";
    }

    function rgbOf(hex) {
        const n = parseInt(String(hex).replace("#", "").slice(0, 6), 16);
        return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
    }

    function rampAt(stops, t) {
        const cs = stops.map(rgbOf);
        if (cs.length === 1) return cs[0];
        const at = Math.max(0, Math.min(1, t)) * (cs.length - 1);
        const k = Math.min(Math.floor(at), cs.length - 2);
        const f = at - k;
        return [0, 1, 2].map((i) => Math.round(cs[k][i] + (cs[k + 1][i] - cs[k][i]) * f));
    }

    let measureCtx = null;
    /** A text's width in CSS pixels, at Helvetica's metrics (Arial's are the same). */
    function measure(text, size, bold) {
        if (!measureCtx) measureCtx = document.createElement("canvas").getContext("2d");
        measureCtx.font = (bold ? "700 " : "400 ") + size + "px " + FONT;
        return measureCtx.measureText(String(text)).width;
    }

    function textTop(item) {
        const s = item.size;
        if (item.baseline === "top") return item.y + s * 0.78;
        if (item.baseline === "middle") return item.y + s * 0.35;
        return item.y;
    }

    // -- PNG ------------------------------------------------------------------------------------------------------

    function drawTo(g, fig) {
        g.fillStyle = fig.background || "#ffffff";
        g.fillRect(0, 0, fig.width, fig.height);
        fig.layers.forEach((layer) => {
            g.save();
            if (layer.clip) { g.beginPath(); g.rect(...layer.clip); g.clip(); }
            layer.items.forEach((it) => {
                if (it.t === "image") {
                    g.drawImage(it.canvas, it.x, it.y, it.w, it.h);
                } else if (it.t === "dots") {
                    g.fillStyle = css(it.color, it.alpha);
                    g.beginPath();
                    for (let i = 0; i < it.xs.length; i += 1) {
                        g.moveTo(it.xs[i] + it.r, it.ys[i]);
                        g.arc(it.xs[i], it.ys[i], it.r, 0, Math.PI * 2);
                    }
                    g.fill();
                } else if (it.t === "lines") {
                    g.strokeStyle = css(it.color, it.alpha);
                    g.lineWidth = it.width || 1;
                    g.lineCap = "round";
                    g.beginPath();
                    for (let k = 0; k < it.segs.length; k += 4) { g.moveTo(it.segs[k], it.segs[k + 1]); g.lineTo(it.segs[k + 2], it.segs[k + 3]); }
                    g.stroke();
                } else if (it.t === "rect") {
                    if (it.stroke) { g.strokeStyle = css(it.color, it.alpha); g.lineWidth = it.stroke; g.strokeRect(it.x, it.y, it.w, it.h); }
                    else { g.fillStyle = css(it.color, it.alpha); g.fillRect(it.x, it.y, it.w, it.h); }
                } else if (it.t === "text") {
                    g.fillStyle = css(it.color, it.alpha);
                    g.font = (it.bold ? "700 " : "400 ") + it.size + "px " + FONT;
                    g.textAlign = it.align || "left";
                    g.textBaseline = "alphabetic";
                    g.fillText(it.text, it.x, textTop(it));
                } else if (it.t === "ramp") {
                    const grad = g.createLinearGradient(it.x, 0, it.x + it.w, 0);
                    it.stops.forEach((s, k) => grad.addColorStop(it.stops.length > 1 ? k / (it.stops.length - 1) : 0, s));
                    g.fillStyle = grad;
                    g.fillRect(it.x, it.y, it.w, it.h);
                }
            });
            g.restore();
        });
    }

    function png(fig, scale) {
        const s = scale || Math.max(2, window.devicePixelRatio || 1);
        const out = document.createElement("canvas");
        out.width = Math.round(fig.width * s);
        out.height = Math.round(fig.height * s);
        const g = out.getContext("2d");
        g.scale(s, s);
        drawTo(g, fig);
        return new Promise((resolve) => out.toBlob((blob) => resolve(blob), "image/png"));
    }

    // -- SVG ------------------------------------------------------------------------------------------------------

    function esc(s) {
        return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    }

    function num(v) {
        return String(Math.round(v * 100) / 100);
    }

    function svg(fig) {
        const out = [];
        const defs = [];
        let gid = 0;
        out.push('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="' + num(fig.width)
            + '" height="' + num(fig.height) + '" viewBox="0 0 ' + num(fig.width) + " " + num(fig.height) + '">');
        out.push('<rect width="100%" height="100%" fill="' + (fig.background || "#ffffff") + '"/>');
        fig.layers.forEach((layer, li) => {
            let clip = "";
            if (layer.clip) {
                defs.push('<clipPath id="clip' + li + '"><rect x="' + num(layer.clip[0]) + '" y="' + num(layer.clip[1]) + '" width="'
                    + num(layer.clip[2]) + '" height="' + num(layer.clip[3]) + '"/></clipPath>');
                clip = ' clip-path="url(#clip' + li + ')"';
            }
            out.push('<g id="' + esc(layer.name.replace(/\s+/g, "_")) + '" data-name="' + esc(layer.name) + '"' + clip + ">");
            layer.items.forEach((it) => {
                if (it.t === "image") {
                    out.push('<image x="' + num(it.x) + '" y="' + num(it.y) + '" width="' + num(it.w) + '" height="' + num(it.h)
                        + '" preserveAspectRatio="none" xlink:href="' + it.canvas.toDataURL("image/png") + '"/>');
                } else if (it.t === "dots") {
                    const parts = ['<g fill="' + css(it.color) + '"' + (it.alpha < 1 ? ' fill-opacity="' + num(it.alpha) + '"' : "") + ">"];
                    for (let i = 0; i < it.xs.length; i += 1) parts.push('<circle cx="' + num(it.xs[i]) + '" cy="' + num(it.ys[i]) + '" r="' + num(it.r) + '"/>');
                    parts.push("</g>");
                    out.push(parts.join(""));
                } else if (it.t === "lines") {
                    let d = "";
                    for (let k = 0; k < it.segs.length; k += 4) d += "M" + num(it.segs[k]) + " " + num(it.segs[k + 1]) + "L" + num(it.segs[k + 2]) + " " + num(it.segs[k + 3]);
                    out.push('<path d="' + d + '" fill="none" stroke="' + css(it.color) + '" stroke-opacity="' + num(it.alpha) + '" stroke-width="'
                        + num(it.width || 1) + '" stroke-linecap="round"/>');
                } else if (it.t === "rect") {
                    const paint = it.stroke ? 'fill="none" stroke="' + css(it.color) + '" stroke-width="' + num(it.stroke) + '"' : 'fill="' + css(it.color) + '"';
                    out.push('<rect x="' + num(it.x) + '" y="' + num(it.y) + '" width="' + num(it.w) + '" height="' + num(it.h) + '" ' + paint
                        + (it.alpha !== undefined && it.alpha < 1 ? ' opacity="' + num(it.alpha) + '"' : "") + "/>");
                } else if (it.t === "text") {
                    const anchor = it.align === "right" ? "end" : it.align === "center" ? "middle" : "start";
                    out.push('<text x="' + num(it.x) + '" y="' + num(textTop(it)) + '" font-family="' + FONT + '" font-size="' + num(it.size)
                        + '"' + (it.bold ? ' font-weight="700"' : "") + ' text-anchor="' + anchor + '" fill="' + css(it.color) + '"'
                        + (it.alpha !== undefined && it.alpha < 1 ? ' fill-opacity="' + num(it.alpha) + '"' : "") + ">" + esc(it.text) + "</text>");
                } else if (it.t === "ramp") {
                    gid += 1;
                    defs.push('<linearGradient id="ramp' + gid + '" x1="0" x2="1" y1="0" y2="0">' + it.stops.map((s, k) =>
                        '<stop offset="' + num(it.stops.length > 1 ? k / (it.stops.length - 1) : 0) + '" stop-color="' + s + '"/>').join("") + "</linearGradient>");
                    out.push('<rect x="' + num(it.x) + '" y="' + num(it.y) + '" width="' + num(it.w) + '" height="' + num(it.h) + '" fill="url(#ramp' + gid + ')"/>');
                }
            });
            out.push("</g>");
        });
        out.push("</svg>");
        out.splice(1, 0, "<defs>" + defs.join("") + "</defs>");
        return new Blob([out.join("\n")], { type: "image/svg+xml" });
    }

    // -- PDF ------------------------------------------------------------------------------------------------------

    //: Characters past ASCII that WinAnsiEncoding holds (the rest are written as a plain stand-in).
    const WIN = { "µ": 0xb5, "–": 0x96, "—": 0x97, "×": 0xd7, "·": 0xb7, "°": 0xb0, "²": 0xb2, "±": 0xb1, "‘": 0x91,
        "’": 0x92, "“": 0x93, "”": 0x94, "…": 0x85, "é": 0xe9, "è": 0xe8, "ü": 0xfc, "ö": 0xf6, "ä": 0xe4 };
    const STAND_IN = { "→": "->", "←": "<-", "≥": ">=", "≤": "<=", "−": "-", "α": "alpha", "β": "beta", "γ": "gamma" };

    function pdfString(text) {
        let out = "";
        for (const ch of String(text)) {
            const code = ch.codePointAt(0);
            if (code >= 32 && code < 127) out += ch === "(" || ch === ")" || ch === "\\" ? "\\" + ch : ch;
            else if (WIN[ch]) out += "\\" + WIN[ch].toString(8).padStart(3, "0");
            else out += STAND_IN[ch] || "?";
        }
        return "(" + out + ")";
    }

    async function deflate(bytes) {
        if (typeof CompressionStream !== "function") return null;
        const stream = new Blob([bytes]).stream().pipeThrough(new CompressionStream("deflate"));
        return new Uint8Array(await new Response(stream).arrayBuffer());
    }

    /** A canvas as a PDF image: its RGB, and its alpha as a soft mask when any pixel is not opaque. */
    async function pdfImage(canvas) {
        const w = canvas.width, h = canvas.height;
        const data = canvas.getContext("2d").getImageData(0, 0, w, h).data;
        const rgb = new Uint8Array(w * h * 3);
        const alpha = new Uint8Array(w * h);
        let clear = false;
        for (let i = 0, o = 0, a = 0; i < data.length; i += 4, o += 3, a += 1) {
            rgb[o] = data[i]; rgb[o + 1] = data[i + 1]; rgb[o + 2] = data[i + 2];
            alpha[a] = data[i + 3];
            if (data[i + 3] !== 255) clear = true;
        }
        const pack = async (bytes) => { const z = await deflate(bytes); return z ? { body: z, filter: "/FlateDecode" } : { body: bytes, filter: null }; };
        return { w, h, rgb: await pack(rgb), alpha: clear ? await pack(alpha) : null };
    }

    async function pdf(fig) {
        const enc = new TextEncoder();
        const H = fig.height;
        const ops = [];
        const gstates = new Map();
        const gs = (a) => {
            const key = Math.round(Math.max(0, Math.min(1, a === undefined ? 1 : a)) * 1000) / 1000;
            if (!gstates.has(key)) gstates.set(key, "GS" + gstates.size);
            return "/" + gstates.get(key) + " gs";
        };
        const col = (c) => (c[0] / 255).toFixed(3) + " " + (c[1] / 255).toFixed(3) + " " + (c[2] / 255).toFixed(3);
        const images = [];
        const k = 0.5523;
        // CSS pixels, y down, on a page in points.
        ops.push("0.75 0 0 -0.75 0 " + num(H * 0.75) + " cm");
        ops.push(col(rgbOf(fig.background || "#ffffff")) + " rg 0 0 " + num(fig.width) + " " + num(H) + " re f");
        for (let li = 0; li < fig.layers.length; li += 1) {
            const layer = fig.layers[li];
            ops.push("/OC /L" + li + " BDC q");
            if (layer.clip) ops.push(layer.clip.map(num).join(" ") + " re W n");
            for (const it of layer.items) {
                if (it.t === "image") {
                    images.push({ name: "Im" + images.length, canvas: it.canvas });
                    ops.push("q " + num(it.w) + " 0 0 " + num(-it.h) + " " + num(it.x) + " " + num(it.y + it.h) + " cm /Im" + (images.length - 1) + " Do Q");
                } else if (it.t === "dots") {
                    const r = it.r, c = r * k;
                    const parts = [gs(it.alpha) + " " + col(it.color) + " rg"];
                    for (let i = 0; i < it.xs.length; i += 1) {
                        const x = it.xs[i], y = it.ys[i];
                        parts.push(num(x + r) + " " + num(y) + " m "
                            + num(x + r) + " " + num(y + c) + " " + num(x + c) + " " + num(y + r) + " " + num(x) + " " + num(y + r) + " c "
                            + num(x - c) + " " + num(y + r) + " " + num(x - r) + " " + num(y + c) + " " + num(x - r) + " " + num(y) + " c "
                            + num(x - r) + " " + num(y - c) + " " + num(x - c) + " " + num(y - r) + " " + num(x) + " " + num(y - r) + " c "
                            + num(x + c) + " " + num(y - r) + " " + num(x + r) + " " + num(y - c) + " " + num(x + r) + " " + num(y) + " c h");
                    }
                    parts.push("f");
                    ops.push(parts.join("\n"));
                } else if (it.t === "lines") {
                    const parts = [gs(it.alpha) + " " + col(it.color) + " RG " + num(it.width || 1) + " w 1 J"];
                    for (let s = 0; s < it.segs.length; s += 4) {
                        parts.push(num(it.segs[s]) + " " + num(it.segs[s + 1]) + " m " + num(it.segs[s + 2]) + " " + num(it.segs[s + 3]) + " l");
                    }
                    parts.push("S");
                    ops.push(parts.join("\n"));
                } else if (it.t === "rect") {
                    if (it.stroke) ops.push(gs(it.alpha) + " " + col(it.color) + " RG " + num(it.stroke) + " w " + [it.x, it.y, it.w, it.h].map(num).join(" ") + " re S");
                    else ops.push(gs(it.alpha) + " " + col(it.color) + " rg " + [it.x, it.y, it.w, it.h].map(num).join(" ") + " re f");
                } else if (it.t === "text") {
                    const width = measure(it.text, it.size, it.bold);
                    const x = it.align === "right" ? it.x - width : it.align === "center" ? it.x - width / 2 : it.x;
                    ops.push(gs(it.alpha) + " " + col(it.color) + " rg BT /" + (it.bold ? "F2" : "F1") + " " + num(it.size) + " Tf 1 0 0 -1 "
                        + num(x) + " " + num(textTop(it)) + " Tm " + pdfString(it.text) + " Tj ET");
                } else if (it.t === "ramp") {
                    // Thin bands, each an editable shape, rather than a shading few editors keep.
                    const bands = 64;
                    const parts = [gs(1)];
                    for (let b = 0; b < bands; b += 1) {
                        parts.push(col(rampAt(it.stops, (b + 0.5) / bands)) + " rg " + num(it.x + (it.w * b) / bands) + " " + num(it.y) + " "
                            + num(it.w / bands + (b < bands - 1 ? 1 : 0)) + " " + num(it.h) + " re f");
                    }
                    ops.push(parts.join("\n"));
                }
            }
            ops.push("Q EMC");
        }
        const contentRaw = enc.encode(ops.join("\n"));
        const contentZ = await deflate(contentRaw);
        const pictures = await Promise.all(images.map((im) => pdfImage(im.canvas)));

        // Objects: 1 catalog, 2 pages, 3 page, 4 content, 5 F1, 6 F2, then the layers, the states, the pictures.
        const objs = [];
        const add = (dict, stream) => { objs.push({ dict, stream }); return objs.length; };
        add(null); add(null); add(null); add(null);
        const f1 = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>");
        const f2 = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>");
        const layerRefs = fig.layers.map((layer) => add("<< /Type /OCG /Name " + pdfString(layer.name) + " >>"));
        const stateRefs = Array.from(gstates.entries()).map(([a, name]) => [name, add("<< /Type /ExtGState /ca " + a + " /CA " + a + " >>")]);
        const pictureRefs = pictures.map((p) => {
            let smask = "";
            if (p.alpha) {
                const m = add("<< /Type /XObject /Subtype /Image /Width " + p.w + " /Height " + p.h + " /ColorSpace /DeviceGray /BitsPerComponent 8"
                    + (p.alpha.filter ? " /Filter " + p.alpha.filter : "") + " /Length " + p.alpha.body.length + " >>", p.alpha.body);
                smask = " /SMask " + m + " 0 R";
            }
            return add("<< /Type /XObject /Subtype /Image /Width " + p.w + " /Height " + p.h + " /ColorSpace /DeviceRGB /BitsPerComponent 8"
                + (p.rgb.filter ? " /Filter " + p.rgb.filter : "") + smask + " /Length " + p.rgb.body.length + " >>", p.rgb.body);
        });
        const W = num(fig.width * 0.75), HH = num(H * 0.75);
        const ocgs = layerRefs.map((r) => r + " 0 R").join(" ");
        objs[0].dict = "<< /Type /Catalog /Pages 2 0 R /OCProperties << /OCGs [" + ocgs + "] /D << /Order [" + ocgs + "] /ON [" + ocgs + "] >> >> >>";
        objs[1].dict = "<< /Type /Pages /Kids [3 0 R] /Count 1 >>";
        objs[2].dict = "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 " + W + " " + HH + "] /Contents 4 0 R /Resources << /Font << /F1 " + f1
            + " 0 R /F2 " + f2 + " 0 R >> /ExtGState << " + stateRefs.map(([n, r]) => "/" + n + " " + r + " 0 R").join(" ")
            + " >> /XObject << " + pictureRefs.map((r, i) => "/Im" + i + " " + r + " 0 R").join(" ")
            + " >> /Properties << " + layerRefs.map((r, i) => "/L" + i + " " + r + " 0 R").join(" ") + " >> >> >>";
        const content = contentZ || contentRaw;
        objs[3].dict = "<< /Length " + content.length + (contentZ ? " /Filter /FlateDecode" : "") + " >>";
        objs[3].stream = content;

        const parts = [];
        const offsets = [];
        let size = 0;
        const put = (chunk) => { const b = typeof chunk === "string" ? enc.encode(chunk) : chunk; parts.push(b); size += b.length; };
        put("%PDF-1.5\n%âã\n");
        objs.forEach((o, i) => {
            offsets.push(size);
            put((i + 1) + " 0 obj\n" + o.dict);
            if (o.stream) { put("\nstream\n"); put(o.stream); put("\nendstream"); }
            put("\nendobj\n");
        });
        const xref = size;
        put("xref\n0 " + (objs.length + 1) + "\n0000000000 65535 f \n" + offsets.map((o) => String(o).padStart(10, "0") + " 00000 n \n").join(""));
        put("trailer\n<< /Size " + (objs.length + 1) + " /Root 1 0 R >>\nstartxref\n" + xref + "\n%%EOF\n");
        return new Blob(parts, { type: "application/pdf" });
    }

    /** `fig` as a file of `fmt` (png, svg, pdf): a Blob. */
    function file(fig, fmt) {
        if (fmt === "svg") return Promise.resolve(svg(fig));
        if (fmt === "pdf") return pdf(fig);
        return png(fig);
    }

    return { file, png, svg, pdf, measure, rgbOf, rampAt };
})();

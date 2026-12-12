/**
 * cellExplorerAnnotationLayers.js - what a derived annotation draws besides its colours.
 *
 * A plugin's annotation (`Plugin.cell_annotations_factory`) is a label per cell, and Cell Explorer colours by it
 * as it does any column. Some annotations mean more than a colour: a pair of cell types from SCIMAP's
 * Cell-cell interaction is also the neighbor lines between them, and how densely they meet. Such an annotation
 * says so in its body (`layers`: `[{id, kind, label, note, url, on}]`), and this file draws them over the image
 * while that annotation is the column shown. A layer with `switch: false` has no switch under the legend: its
 * page (SCIMAP's pair bar over the viewer) turns it on and off, so the control is in one place.
 *
 * Cell Explorer names no plugin here: a layer is a URL that answers float32 in image pixels --
 * `lines`: x0, y0, x1, y1 per line; `density`: x, y, weight per point; `arrows`: x, y, u, v, value, weight per
 * point (u, v in any unit, `style.typical` of them spanning REACH of `style.spacing` pixels; value -1..1 or NaN for
 * none, coloured along `style.stops`; weight 0..1, hidden under `style.min`). Arrows follow SCIMAP Pro's quiver:
 * one per point while they are far enough apart on screen, else the mean of the points in squares that halve as
 * the view zooms. The page that owns a layer restyles it live with the window event
 * `plexora:annotation-layer-style` (`{id, style}`), and keeps the change on its server.
 *
 * Drawn through core's shared overlay (`ctx.layers.addOverlay`), whose context is already in full-resolution
 * image pixels: a stroke width is divided by the zoom to stay one screen pixel.
 */
class CellExplorerAnnotationLayers {

    //: Most lines drawn at once: past this a line is one pixel of a grey mesh; the panel says to zoom in.
    static get MOST_LINES() { return 30000; }
    //: The share of the screen the lines may cover before they wait for a zoom, and the share under which they
    //: are drawn at full strength (fainter between); lines shorter than SHORTEST screen pixels say nothing.
    //: The notebook's map follows the same rule (scimapEmbed.js LINKS_INK).
    static get INK() { return 0.25; }
    static get INK_FULL() { return 0.06; }
    static get SHORTEST() { return 2.5; }
    static get LINE_WIDTH() { return 2.4; }
    //: The density grid: bins across the longer side, and the blur in bins.
    static get BINS() { return 110; }
    static get SIGMA() { return 1.6; }
    //: Arrows (SCIMAP Pro's pl quiver, scimapPolar.js): a typical one spans REACH of the step between arrows;
    //: one per point when points are at least SPACING_PX apart on screen (give or take HYSTERESIS) and at most
    //: CELLS_MOST in view; else squares, BINS_ALONG across the points at fit, halved per zoom octave, of at least
    //: MIN_CELLS points.
    static get REACH() { return 0.9; }
    static get SPACING_PX() { return 14; }
    static get HYSTERESIS() { return 2; }
    static get CELLS_MOST() { return 30000; }
    static get BINS_ALONG() { return 28; }
    static get MIN_CELLS() { return 3; }

    constructor(controller) {
        this.controller = controller;
        this.ctx = controller.ctx;
        this.host = null;           // the switches, under the legend
        this.key = null;            // the annotation + fingerprint the layers were read for
        this.layers = [];           // [{spec, on, data, surface}]
        this.handle = null;
        this.shown = true;
        this.note = null;
        this.onStyle = (event) => {
            const detail = event && event.detail;
            const layer = detail && this.layers.find((l) => l.spec.id === detail.id);
            if (!layer || !detail.style) return;
            layer.spec = Object.assign({}, layer.spec, { style: Object.assign({}, layer.spec.style || {}, detail.style) });
            this.handle?.invalidate();
        };
        if (typeof window !== "undefined") window.addEventListener("plexora:annotation-layer-style", this.onStyle);
    }

    /** The column shown changed or was redrawn: the layers of `descriptor`, or none. */
    render(descriptor) {
        const specs = descriptor && descriptor.derived && Array.isArray(descriptor.layers) ? descriptor.layers : [];
        const key = specs.length ? `${descriptor.name}|${descriptor.fingerprint || ""}` : null;
        if (key === this.key) return;
        this.key = key;
        // A layer whose URL is unchanged keeps what it read: a restyle (the arrows' sliders) reads nothing again.
        const kept = new Map(this.layers.filter((l) => l.data).map((l) => [l.spec.url, l]));
        this.layers = specs.filter((s) => s && s.url && (s.kind === "lines" || s.kind === "density" || s.kind === "arrows"))
            .map((spec) => {
                const old = kept.get(spec.url);
                return old ? Object.assign(old, { spec, on: Boolean(spec.on) })
                    : { spec, on: Boolean(spec.on), data: null, surface: null, loading: null };
            });
        this.paintSwitches();
        if (!this.layers.length) {
            this.handle?.remove();
            this.handle = null;
            return;
        }
        if (!this.handle) {
            this.handle = this.ctx.layers?.addOverlay?.({
                id: "annotation-layers",
                kind: "shapes",
                draw: (opts) => this.draw(opts),
            }) || null;
        }
        this.handle?.setVisible(this.shown);
        this.layers.forEach((layer) => { if (layer.on) this.load(layer); });
        this.handle?.invalidate();
    }

    /** The tool was hidden or shown again: the layers go with the colours core takes away. */
    setShown(shown) {
        this.shown = shown;
        this.handle?.setVisible(shown && this.layers.length > 0);
        if (shown) this.handle?.invalidate();
    }

    destroy() {
        if (typeof window !== "undefined") window.removeEventListener("plexora:annotation-layer-style", this.onStyle);
        this.handle?.remove();
        this.handle = null;
        this.host?.remove();
        this.host = null;
        this.layers = [];
        this.key = null;
    }

    async load(layer) {
        if (layer.data || layer.loading) return;
        const key = this.key;
        layer.loading = (async () => {
            try {
                const response = await fetch(layer.spec.url, { credentials: "same-origin" });
                if (!response.ok) throw new Error(String(response.status));
                const data = new Float32Array(await response.arrayBuffer());
                if (key !== this.key) return;
                layer.data = data;
                if (layer.spec.kind === "density") layer.surface = CellExplorerAnnotationLayers.surface(data);
                if (layer.spec.kind === "arrows") layer.points = CellExplorerAnnotationLayers.extent(data, 6);
            } catch (error) {
                console.error(`Cell Explorer: could not read the layer "${layer.spec.id}"`, error);
                layer.failed = true;
            } finally {
                layer.loading = null;
            }
            this.paintSwitches();
            this.handle?.invalidate();
        })();
    }

    // -- the switches ------------------------------------------------------------------------------------------

    paintSwitches() {
        if (!this.host || !this.host.isConnected) {
            const anchor = this.controller.el("cell_explorer_continuous") || this.controller.el("cell_explorer_legend_section");
            if (!anchor) return;
            // One block per panel: the panel's ids are looked up page-wide (`el`), so a second controller on the
            // page takes this block over rather than adding another.
            const next = anchor.nextElementSibling;
            if (next && next.classList.contains("cex-layers")) {
                this.host = next;
            } else {
                this.host = document.createElement("div");
                this.host.className = "cex-layers";
                this.host.setAttribute("role", "group");
                this.host.setAttribute("aria-label", "Drawn with this column");
                anchor.after(this.host);
            }
        }
        this.host.textContent = "";
        // A layer switched elsewhere (`switch: false`: SCIMAP's pair bar on the viewer) has no row here; the block
        // then shows only its note, when there is one.
        const rows = this.layers.filter((layer) => layer.spec.switch !== false || layer.failed);
        this.host.hidden = !rows.length;
        this.host.classList.toggle("is-note-only", !rows.length);
        this.note = null;
        for (const layer of rows) {
            const row = document.createElement("label");
            row.className = "cex-layer";
            row.title = layer.spec.note || "";
            const name = document.createElement("span");
            name.className = "cex-layer-label";
            name.textContent = layer.spec.label || layer.spec.id;
            const input = document.createElement("input");
            input.type = "checkbox";
            input.className = "channel-toggle-switch";
            input.checked = layer.on;
            input.setAttribute("aria-label", name.textContent);
            input.addEventListener("change", () => {
                layer.on = input.checked;
                if (layer.on) this.load(layer);
                this.handle?.invalidate();
                this.paintNote(null);
            });
            row.append(name, input);
            this.host.append(row);
            if (layer.failed) {
                const said = document.createElement("p");
                said.className = "cex-hint cex-layer-note";
                said.textContent = "Could not be read.";
                this.host.append(said);
            }
        }
        this.note = document.createElement("p");
        this.note.className = "cex-hint cex-layer-note";
        this.note.hidden = true;
        this.host.append(this.note);
    }

    /** One line under the switches ("Zoom in to see the 41,204 links"), written only when it changes. */
    paintNote(text) {
        if (!this.note) return;
        const value = text || "";
        if (this.note.textContent === value) return;
        this.note.textContent = value;
        this.note.hidden = !value;
        if (this.host && this.host.classList.contains("is-note-only")) this.host.hidden = !value;
    }

    // -- drawing -----------------------------------------------------------------------------------------------

    draw(opts) {
        const context = opts.context;
        const zoom = opts.zoom || 1;
        const view = this.ctx.viewer?.viewportImageBounds?.(32) || null;
        let said = null;
        for (const layer of this.layers) {
            if (!layer.on || !layer.data) continue;
            if (layer.spec.kind === "density") this.drawDensity(context, layer.surface);
            else if (layer.spec.kind === "arrows") said = this.drawArrows(context, layer, zoom, view) || said;
            else said = this.drawLines(context, layer.data, zoom, view) || said;
        }
        this.paintNote(said);
    }

    /** Lines that touch the view, one screen pixel wide; none past MOST_LINES, and the note says so. */
    drawLines(context, data, zoom, view) {
        const n = Math.floor(data.length / 4);
        const most = CellExplorerAnnotationLayers.MOST_LINES;
        // Offsets of the lines in view, in one buffer kept between frames (this runs on every camera move).
        if (!this.picked || this.picked.length < Math.min(n, most)) this.picked = new Int32Array(Math.min(n, most));
        const picked = this.picked;
        const x0 = view ? view.minX : -Infinity, x1 = view ? view.maxX : Infinity;
        const y0 = view ? view.minY : -Infinity, y1 = view ? view.maxY : Infinity;
        let count = 0;
        for (let o = 0; o < 4 * n; o += 4) {
            const ax = data[o], ay = data[o + 1], bx = data[o + 2], by = data[o + 3];
            if (!(ax >= x0 && ax <= x1 && ay >= y0 && ay <= y1) && !(bx >= x0 && bx <= x1 && by >= y0 && by <= y1)) continue;
            if (count < most) picked[count] = o;
            count += 1;
        }
        if (count > CellExplorerAnnotationLayers.MOST_LINES) {
            return `Zoom in to see the ${count.toLocaleString()} links`;
        }
        // How much of the screen the lines would cover (`zoom`: screen pixels per image pixel): past INK they are
        // a mesh that hides the cells and the image, so they wait for a zoom; fainter as they crowd.
        const lengths = [];
        const step = Math.max(1, Math.floor(count / 4000));
        for (let k = 0; k < count; k += step) {
            const o = picked[k];
            lengths.push(Math.hypot(data[o + 2] - data[o], data[o + 3] - data[o + 1]) * zoom);
        }
        lengths.sort((a, b) => a - b);
        const median = lengths.length ? lengths[lengths.length >> 1] : 0;
        const mean = lengths.length ? lengths.reduce((a, b) => a + b, 0) / lengths.length : 0;
        const area = view ? Math.max(1, (view.maxX - view.minX) * (view.maxY - view.minY) * zoom * zoom) : Infinity;
        // Each line is LINE_WIDTH screen pixels wide here (its dark edge), where the notebook's are one.
        const ink = (mean * count * CellExplorerAnnotationLayers.LINE_WIDTH) / area;
        if (count && (ink > CellExplorerAnnotationLayers.INK || median < CellExplorerAnnotationLayers.SHORTEST)) {
            return `Zoom in to see the ${count.toLocaleString()} links`;
        }
        const fade = Math.max(0.3, Math.min(1, CellExplorerAnnotationLayers.INK_FULL / Math.max(ink, 1e-6)));
        context.save();
        context.lineCap = "round";
        // One path, stroked twice: light over the image with a dark edge under it, so a line reads on a dark
        // fluorescence image and on a light brightfield one.
        const path = new Path2D();
        for (let k = 0; k < count; k += 1) {
            const o = picked[k];
            path.moveTo(data[o], data[o + 1]);
            path.lineTo(data[o + 2], data[o + 3]);
        }
        for (const [width, color] of [[CellExplorerAnnotationLayers.LINE_WIDTH, `rgba(15, 23, 42, ${(0.45 * fade).toFixed(3)})`],
            [1.1, `rgba(255, 255, 255, ${(0.85 * fade).toFixed(3)})`]]) {
            context.lineWidth = width / zoom;
            context.strokeStyle = color;
            context.stroke(path);
        }
        context.restore();
        return null;
    }

    // -- arrows --------------------------------------------------------------------------------------------------

    /** One arrow per point, or the mean of squares, coloured by value: at most CELLS_MOST strokes a frame. */
    drawArrows(context, layer, zoom, view) {
        const C = CellExplorerAnnotationLayers;
        const style = layer.spec.style || {};
        const data = layer.data;
        const n = Math.floor(data.length / 6);
        if (!n || !layer.points) return null;
        const spacing = Number(style.spacing) > 0 ? Number(style.spacing) : 1;
        const x0 = view ? view.minX : -Infinity, x1 = view ? view.maxX : Infinity;
        const y0 = view ? view.minY : -Infinity, y1 = view ? view.maxY : Infinity;
        let inView = 0;
        for (let o = 0; o < 6 * n; o += 6) {
            const x = data[o], y = data[o + 1];
            if (x >= x0 && x <= x1 && y >= y0 && y <= y1) inView += 1;
        }
        const px = spacing * zoom;
        const was = layer.level || "field";
        const far = was === "cells" ? px >= C.SPACING_PX - C.HYSTERESIS : px >= C.SPACING_PX + C.HYSTERESIS;
        const level = far && inView <= C.CELLS_MOST ? "cells" : "field";
        layer.level = level;
        let pts = data, stride = 6, count = n, step = spacing, said;
        if (level === "field") {
            const e = layer.points;
            const long = Math.max(e.maxX - e.minX, e.maxY - e.minY, 1);
            const viewLong = view ? Math.max(view.maxX - view.minX, view.maxY - view.minY, 1) : long;
            const octave = Math.max(0, Math.round(Math.log2(long / viewLong)));
            layer.bins = layer.bins || new Map();
            if (!layer.bins.has(octave)) {
                if (layer.bins.size > 6) layer.bins.clear();
                layer.bins.set(octave, C.binArrows(data, e, long / C.BINS_ALONG / 2 ** octave));
            }
            const binned = layer.bins.get(octave);
            pts = binned.data; stride = 6; count = binned.count; step = binned.size;
            said = `Mean of the cells in each ${Math.round(step).toLocaleString()} px square`;
        } else {
            said = "One arrow per cell";
        }
        const typical = Number(style.typical) > 0 ? Number(style.typical) : 1;
        const k = (Number(style.scale) || 1) * C.REACH * step / typical;
        const min = Number(style.min) || 0;
        const lut = C.lut(style.stops || ["#440154", "#fde725"]);
        const toward = style.color === "toward";
        const BUCKETS = 32;
        const paths = Array.from({ length: BUCKETS + 1 }, () => null);
        const casing = new Path2D();
        let drawn = 0;
        for (let i = 0; i < count; i += 1) {
            const o = i * stride;
            const x = pts[o], y = pts[o + 1];
            if (!(x >= x0 && x <= x1 && y >= y0 && y <= y1)) continue;
            if (pts[o + 5] < min) continue;
            const dx = pts[o + 2] * k, dy = pts[o + 3] * k;
            const len = Math.hypot(dx, dy);
            if (!(len * zoom >= 1.5)) continue;
            const value = pts[o + 4];
            const t = toward ? (value === value ? (value + 1) / 2 : -1) : Math.min(1, Math.max(0, pts[o + 5]));
            const b = t < 0 ? BUCKETS : Math.min(BUCKETS - 1, Math.floor(t * BUCKETS));
            const path = paths[b] || (paths[b] = new Path2D());
            const tx = x + dx, ty = y + dy;
            const h = Math.min(len * 0.38, 7 / zoom);
            const ux = dx / len, uy = dy / len;
            for (const p of [path, casing]) {
                p.moveTo(x, y);
                p.lineTo(tx, ty);
                p.moveTo(tx - h * (ux * 0.87 - uy * 0.5), ty - h * (uy * 0.87 + ux * 0.5));
                p.lineTo(tx, ty);
                p.lineTo(tx - h * (ux * 0.87 + uy * 0.5), ty - h * (uy * 0.87 - ux * 0.5));
            }
            drawn += 1;
        }
        if (!drawn) return said;
        const width = level === "field" ? 2.0 : 1.6;
        context.save();
        context.globalAlpha = Math.min(1, Math.max(0.1, Number(style.opacity) || 0.9));
        context.lineCap = "round";
        context.lineJoin = "round";
        // A white casing under each arrow so it reads over a dark fluorescence image and over coloured cells.
        context.lineWidth = (width + 2) / zoom;
        context.strokeStyle = "rgba(255, 255, 255, 0.82)";
        context.stroke(casing);
        context.lineWidth = width / zoom;
        paths.forEach((path, b) => {
            if (!path) return;
            if (b === BUCKETS) context.strokeStyle = style.none || "#d9d9d9";
            else {
                const i = Math.round(((b + 0.5) / BUCKETS) * 255) * 3;
                context.strokeStyle = `rgb(${lut[i]}, ${lut[i + 1]}, ${lut[i + 2]})`;
            }
            context.stroke(path);
        });
        context.restore();
        return said;
    }

    /** The points' bounding box (`stride` floats a point, x and y first). */
    static extent(data, stride) {
        let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
        for (let o = 0; o < data.length; o += stride) {
            const x = data[o], y = data[o + 1];
            if (x < minX) minX = x;
            if (x > maxX) maxX = x;
            if (y < minY) minY = y;
            if (y > maxY) maxY = y;
        }
        return { minX, minY, maxX, maxY };
    }

    /** Squares of `size` anchored at the points' corner: the mean position, vector, value (over points that
     *  have one) and weight of each square with at least MIN_CELLS points, as SCIMAP Pro's binField. */
    static binArrows(data, e, size) {
        const n = Math.floor(data.length / 6);
        const nx = Math.max(1, Math.floor((e.maxX - e.minX) / size) + 1);
        const slot = new Map();
        const acc = [];
        for (let i = 0; i < n; i += 1) {
            const o = i * 6;
            const x = data[o], y = data[o + 1];
            if (x !== x || y !== y) continue;
            const id = Math.floor((y - e.minY) / size) * nx + Math.floor((x - e.minX) / size);
            let a = slot.get(id);
            if (a === undefined) { a = acc.length; slot.set(id, a); acc.push(new Float64Array(8)); }
            const s = acc[a];
            s[0] += x; s[1] += y; s[2] += data[o + 2]; s[3] += data[o + 3]; s[5] += data[o + 5]; s[6] += 1;
            if (data[o + 4] === data[o + 4]) { s[4] += data[o + 4]; s[7] += 1; }
        }
        const kept = acc.filter((s) => s[6] >= CellExplorerAnnotationLayers.MIN_CELLS);
        const out = new Float32Array(kept.length * 6);
        kept.forEach((s, j) => {
            const c = s[6];
            out.set([s[0] / c, s[1] / c, s[2] / c, s[3] / c, s[7] ? s[4] / s[7] : NaN, s[5] / c], j * 6);
        });
        return { data: out, count: kept.length, size };
    }

    /** 256 colours along `stops` (hex), r, g, b each. */
    static lut(stops) {
        const key = stops.join(",");
        CellExplorerAnnotationLayers.luts = CellExplorerAnnotationLayers.luts || new Map();
        const hit = CellExplorerAnnotationLayers.luts.get(key);
        if (hit) return hit;
        const rgb = stops.map((h) => { const v = parseInt(String(h).slice(1), 16); return [(v >> 16) & 255, (v >> 8) & 255, v & 255]; });
        const out = new Uint8Array(768);
        for (let i = 0; i < 256; i += 1) {
            const at = (i / 255) * (rgb.length - 1);
            const k = Math.min(Math.floor(at), rgb.length - 2);
            const f = at - k;
            for (let c = 0; c < 3; c += 1) out[i * 3 + c] = Math.round(rgb[k][c] + (rgb[k + 1][c] - rgb[k][c]) * f);
        }
        CellExplorerAnnotationLayers.luts.set(key, out);
        return out;
    }

    drawDensity(context, surface) {
        if (!surface) return;
        context.save();
        context.globalAlpha = 0.78;
        context.imageSmoothingEnabled = true;
        context.drawImage(surface.canvas, surface.x0, surface.y0, surface.width, surface.height);
        context.restore();
    }

    /** The points' weights summed into a grid over their extent and blurred: a canvas, and where it goes. */
    static surface(data) {
        const n = Math.floor(data.length / 3);
        if (!n) return null;
        let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
        for (let i = 0; i < n; i += 1) {
            const x = data[3 * i], y = data[3 * i + 1];
            if (x < x0) x0 = x;
            if (x > x1) x1 = x;
            if (y < y0) y0 = y;
            if (y > y1) y1 = y;
        }
        const span = Math.max(x1 - x0, y1 - y0, 1);
        const bin = span / CellExplorerAnnotationLayers.BINS;
        const pad = 4;
        const w = Math.ceil((x1 - x0) / bin) + 1 + 2 * pad;
        const h = Math.ceil((y1 - y0) / bin) + 1 + 2 * pad;
        let grid = new Float32Array(w * h);
        for (let i = 0; i < n; i += 1) {
            const gx = Math.floor((data[3 * i] - x0) / bin) + pad;
            const gy = Math.floor((data[3 * i + 1] - y0) / bin) + pad;
            grid[gy * w + gx] += data[3 * i + 2];
        }
        grid = CellExplorerAnnotationLayers.blur(grid, w, h, CellExplorerAnnotationLayers.SIGMA);
        let peak = 0;
        for (let i = 0; i < grid.length; i += 1) if (grid[i] > peak) peak = grid[i];
        if (!(peak > 0)) return null;
        const canvas = document.createElement("canvas");
        canvas.width = w;
        canvas.height = h;
        const g = canvas.getContext("2d");
        const image = g.createImageData(w, h);
        // The notebook's density colours (scimapEmbed.js DENSITY_STOPS): pale yellow to dark red.
        const stops = [[255, 237, 160], [254, 178, 76], [240, 59, 32], [189, 0, 38]];
        for (let i = 0; i < grid.length; i += 1) {
            const t = grid[i] / peak;
            if (t < 0.04) continue;
            const at = Math.min(t, 1) * (stops.length - 1);
            const k = Math.min(Math.floor(at), stops.length - 2);
            const f = at - k;
            const o = 4 * i;
            for (let c = 0; c < 3; c += 1) image.data[o + c] = Math.round(stops[k][c] + (stops[k + 1][c] - stops[k][c]) * f);
            image.data[o + 3] = Math.round(255 * Math.min(1, 0.25 + 0.75 * t));
        }
        g.putImageData(image, 0, 0);
        return { canvas, x0: x0 - pad * bin, y0: y0 - pad * bin, width: w * bin, height: h * bin };
    }

    /** A separable Gaussian blur of a grid. */
    static blur(grid, w, h, sigma) {
        const r = Math.max(1, Math.ceil(3 * sigma));
        const kernel = new Float32Array(2 * r + 1);
        let sum = 0;
        for (let i = -r; i <= r; i += 1) { kernel[i + r] = Math.exp(-(i * i) / (2 * sigma * sigma)); sum += kernel[i + r]; }
        for (let i = 0; i < kernel.length; i += 1) kernel[i] /= sum;
        const tmp = new Float32Array(w * h);
        const out = new Float32Array(w * h);
        for (let y = 0; y < h; y += 1) {
            for (let x = 0; x < w; x += 1) {
                let v = 0;
                for (let k = -r; k <= r; k += 1) { const xx = x + k; if (xx >= 0 && xx < w) v += grid[y * w + xx] * kernel[k + r]; }
                tmp[y * w + x] = v;
            }
        }
        for (let y = 0; y < h; y += 1) {
            for (let x = 0; x < w; x += 1) {
                let v = 0;
                for (let k = -r; k <= r; k += 1) { const yy = y + k; if (yy >= 0 && yy < h) v += tmp[yy * w + x] * kernel[k + r]; }
                out[y * w + x] = v;
            }
        }
        return out;
    }
}

if (typeof module !== "undefined" && module.exports) {
    module.exports = CellExplorerAnnotationLayers;
}

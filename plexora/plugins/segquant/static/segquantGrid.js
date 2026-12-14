/* Segment & Quantify: the Auto-optimize settings grid.
 *
 * After the trials, one window per setting tried, all showing the same part
 * of the preview's area: the nuclear stain the trials were scored on, with
 * that setting's outlines. Scrolling zooms and dragging moves every window
 * together, so the person compares like with like and clicks the one that
 * looks best. Rows are scales (two when the scale check disagrees), columns
 * are seed thresholds. Nothing is applied until "Use these settings".
 */
(function () {
    "use strict";

    // Looked up when called: the plugin's scripts arrive in no fixed order.
    const P = () => window.SegquantPages;
    const h = (...args) => P().h(...args);
    const icon = (...args) => P().icon(...args);
    const um = (v) => `${Number(v).toPrecision(3)} µm/px`;
    const pct = (v) => (v == null ? "?" : `${Math.round(v * 100)}%`);

    class SegquantGrid {
        constructor(controller) {
            this.c = controller;
            this.root = null;
            this.view = null;
            this.images = new Map();
            this.canvases = [];
        }

        get o() { return this.c.state.optimise; }

        open() {
            const o = this.o;
            if (!o?.result) return;
            const [x0, y0, x1, y1] = o.region;
            this.size = { w: x1 - x0, h: y1 - y0 };
            // Start on the area's centre with about 320 px of it across a
            // window: close enough to judge outlines, wide enough for context.
            this.view = { cx: this.size.w / 2, cy: this.size.h / 2, span: Math.min(320, this.size.w, this.size.h) };
            this.stain = this.load(this.c.api.optimiseStainUrl(o.result.stamp));
            if (!this.root) {
                this.root = h("div", { class: "sq-modal-backdrop sq-grid-backdrop", role: "presentation",
                    onclick: (e) => { if (e.target === this.root) this.close(); } });
                this.onKey = (e) => {
                    if (e.key === "Escape") this.close();
                    if (e.key === "Enter" && !e.defaultPrevented) { e.preventDefault(); this.use(); }
                };
                document.addEventListener("keydown", this.onKey);
                document.body.appendChild(this.root);
                this.observer = new ResizeObserver(() => this.paint());
            }
            this.draw();
        }

        close() {
            if (!this.root) return;
            document.removeEventListener("keydown", this.onKey);
            this.observer?.disconnect();
            this.root.remove();
            this.root = null;
            this.c.render();
        }

        load(src) {
            if (this.images.has(src)) return this.images.get(src);
            const img = new Image();
            img.onload = () => this.paint();
            img.onerror = () => this.images.delete(src);
            img.src = src;
            this.images.set(src, img);
            return img;
        }

        use() {
            const pick = this.o?.pick;
            this.close();
            if (pick && pick !== this.o?.result?.current?.key) this.c.applyOptimise();
        }

        draw() {
            if (!this.root) return;
            const o = this.o;
            const r = o.result;
            const seeds = r.rules?.seeds || [];
            const two = r.grid.length > 1;
            const show = this.c.optimiseShow();
            const hasBoth = String(show).includes(",") || this.c.optimiseLayers().length > 1;

            const rowHead = (row) => h("div", { class: "sq-grid-rowhead" },
                h("strong", { text: row.nuclei ? "Nuclei's scale" : "File's scale" }),
                h("span", { text: um(row.scale ?? r.scale.file) }));

            const tile = (t) => {
                const tags = [];
                if (t.key === r.suggestion?.key) tags.push(h("span", { class: "sq-grid-tag is-suggested" }, icon("wand-magic-sparkles"), " Suggested"));
                if (t.key === r.current?.key) tags.push(h("span", { class: "sq-grid-tag" }, "Current"));
                const canvas = h("canvas", { class: "sq-grid-canvas", "data-key": t.key });
                this.bindCanvas(canvas);
                return h("button", { type: "button", class: `sq-grid-tile${t.key === o.pick ? " is-picked" : ""}`,
                    "aria-pressed": String(t.key === o.pick),
                    "aria-label": `Seed threshold ${t.seed.toFixed(2)}, ${t.objects} nuclei`,
                    onclick: (e) => { if (!this.dragged) this.c.pickOptimise(t.key); e.currentTarget.blur(); },
                    ondblclick: () => { this.c.pickOptimise(t.key); this.use(); } },
                    h("span", { class: "sq-grid-frame" }, canvas, h("span", { class: "sq-grid-tags" }, tags)),
                    h("span", { class: "sq-grid-caption" },
                        h("strong", { text: `${P().fmtCount(t.objects)} nuclei` }),
                        h("span", { text: `${pct(t.coverage)} of the stain` })));
            };

            const picked = this.c.optimiseTrial(o.pick);
            const keep = !picked || picked.key === r.current?.key;
            const area = `${this.size.w} × ${this.size.h} px`;
            this.root.replaceChildren(h("div", { class: "sq-modal sq-grid", role: "dialog", "aria-modal": "true", "aria-label": "Auto-optimize settings" },
                h("header", { class: "sq-mm-head" },
                    h("div", {},
                        h("h2", { text: "Auto-optimize settings" }),
                        h("p", { class: "sq-meta", text: `Click the window that looks best · ${area} · outlines on ${r.channel || "the nuclear stain"}` })),
                    h("div", { class: "sq-grid-headtools" },
                        hasBoth ? P().segmented([["nuclei", "Nuclei", "circle-dot"], ["cells", "Cells", "draw-polygon"], ["cells,nuclei", "Both", "object-ungroup"]],
                            show, (v) => { this.c.setShow(v); this.draw(); }) : null,
                        h("button", { type: "button", class: "sq-icon-button", "aria-label": "Close", title: "Close (Esc)", onclick: () => this.close() }, icon("xmark")))),
                h("div", { class: `sq-grid-body${two ? " has-rows" : ""}`, style: `--cols: ${seeds.length}` },
                    two ? h("span", {}) : null,
                    seeds.map((s) => h("div", { class: "sq-grid-colhead", text: `Seed ${Number(s).toFixed(2)}` })),
                    r.grid.map((row) => [two ? rowHead(row) : null, row.trials.map(tile)])),
                h("footer", { class: "sq-grid-foot" },
                    h("span", { class: "sq-grid-hint" }, icon("arrows-up-down-left-right"),
                        h("span", { text: "Scroll to zoom, drag to move: every window follows. Double-click a window to use it." })),
                    h("div", { class: "sq-grid-actions" },
                        P().button("Cancel", () => this.close()),
                        P().button(keep ? "Keep current settings" : "Use these settings", () => this.use(), { primary: true, lead: "check" })))));
            this.canvases = [...this.root.querySelectorAll(".sq-grid-canvas")];
            this.canvases.forEach((cv) => this.observer.observe(cv));
            this.paint();
        }

        bindCanvas(canvas) {
            canvas.addEventListener("wheel", (e) => {
                e.preventDefault();
                const rect = canvas.getBoundingClientRect();
                const v = this.view;
                const per = v.span / rect.width;                      // image px per screen px
                const px = v.cx + (e.clientX - rect.left - rect.width / 2) * per;
                const py = v.cy + (e.clientY - rect.top - rect.height / 2) * per;
                const max = Math.max(this.size.w, this.size.h);
                v.span = Math.min(max, Math.max(40, v.span * Math.exp(e.deltaY * 0.0015)));
                const next = v.span / rect.width;
                v.cx = px - (e.clientX - rect.left - rect.width / 2) * next;
                v.cy = py - (e.clientY - rect.top - rect.height / 2) * next;
                this.paint();
            }, { passive: false });
            canvas.addEventListener("pointerdown", (e) => {
                if (e.button !== 0) return;
                const start = { x: e.clientX, y: e.clientY, cx: this.view.cx, cy: this.view.cy };
                const per = this.view.span / canvas.getBoundingClientRect().width;
                this.dragged = false;
                const move = (ev) => {
                    const dx = ev.clientX - start.x, dy = ev.clientY - start.y;
                    if (Math.abs(dx) + Math.abs(dy) > 3) this.dragged = true;
                    this.view.cx = start.cx - dx * per;
                    this.view.cy = start.cy - dy * per;
                    this.paint();
                };
                const up = () => {
                    window.removeEventListener("pointermove", move);
                    window.removeEventListener("pointerup", up);
                    // The click that ends a drag must not pick the window.
                    setTimeout(() => { this.dragged = false; });
                };
                window.addEventListener("pointermove", move);
                window.addEventListener("pointerup", up);
            });
        }

        paint() {
            if (!this.root || !this.view) return;
            const show = this.c.optimiseShow();
            const dpr = window.devicePixelRatio || 1;
            const v = this.view;
            for (const canvas of this.canvases) {
                const w = canvas.clientWidth, hgt = canvas.clientHeight;
                if (!w || !hgt) continue;
                if (canvas.width !== Math.round(w * dpr)) canvas.width = Math.round(w * dpr);
                if (canvas.height !== Math.round(hgt * dpr)) canvas.height = Math.round(hgt * dpr);
                const g = canvas.getContext("2d");
                g.setTransform(1, 0, 0, 1, 0, 0);
                g.fillStyle = "#05070a";
                g.fillRect(0, 0, canvas.width, canvas.height);
                // The part of the area in view, in region pixels; the image's
                // own scale maps it onto the canvas.
                const spanY = v.span * (hgt / w);
                const scale = canvas.width / v.span;
                g.setTransform(scale, 0, 0, scale, (-(v.cx - v.span / 2)) * scale, (-(v.cy - spanY / 2)) * scale);
                if (this.stain.complete && this.stain.naturalWidth > 1) {
                    g.imageSmoothingEnabled = v.span > w;
                    g.drawImage(this.stain, 0, 0, this.size.w, this.size.h);
                    // Blue, as the viewer shows a nuclear stain.
                    g.save();
                    g.globalCompositeOperation = "multiply";
                    g.fillStyle = "rgb(120, 170, 255)";
                    g.fillRect(0, 0, this.size.w, this.size.h);
                    g.restore();
                }
                const outlines = this.load(this.c.api.previewUrl(canvas.dataset.key, show));
                if (outlines.complete && outlines.naturalWidth > 1) {
                    g.imageSmoothingEnabled = false;
                    g.drawImage(outlines, 0, 0, this.size.w, this.size.h);
                }
            }
        }
    }

    window.SegquantGrid = SegquantGrid;
})();

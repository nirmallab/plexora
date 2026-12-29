/* Segment & Quantify: correcting a run's masks on the Review step, and Revert.
 *
 * Owner, 2026-12-13: corrections are made directly on the Review page and
 * show at once; they are saved together at Done. Hovering a cell shows its
 * id, position, area, nucleus and first markers (server: edit.cell_at); a
 * click picks it (Shift adds), a drag round an area picks every cell mostly
 * inside it (server: edit.objects_within; owner 2026-12-13), Delete removes
 * the picked cells, Ctrl/⌘+Z undoes and Ctrl/⌘+Shift+Z redoes. Core's
 * drawing bar (services/drawToolbar.js, PlexoraDrawBar) carries the tools:
 * Select, Pan, Freehand (draw an object the model missed; only nuclei when
 * the cells were grown from them), Split, Delete (a click or an area) and
 * Merge; its Done saves.
 *
 * "At once" is drawing, not saving. The run's cells are drawn through this
 * plugin's own cell layer (ownsCellLayer, on demand) and its colour table:
 * every cell white, a picked one orange, and no entry -- so not drawn --
 * for a cell that is deleted, merged or split while that edit waits. What
 * replaces them is drawn by this plugin's overlay in image pixels: the merged
 * shape, the split parts (each pixel to the nearest seed along a path inside
 * the cell, as SCIMAP Pro's editMask splits), the drawn outline.
 *
 * Save (Done) sends every waiting edit at once (server/edit.py): SCIMAP Pro's
 * editMask, quantify on what changed, the run's files rewritten in place and
 * the project pointed at them again with a soft reload, then this page reloads
 * the mask's tiles (core's reloadLabelLayer) instead of the whole page. The
 * files as they were before the first save are kept in the run's folder for a
 * week (owner), which is what "Undo all corrections" puts back. What waits and
 * what was undone are kept in localStorage per project.
 *
 * Drawing follows QC's pen (plugins/qc/static/qcDraw.js, QcFreehand): the
 * viewer is overruled per gesture (`preventDefaultAction`), a drag with
 * Select or Delete draws an area, one with Split or Merge still pans, Space
 * pans while held, Escape backs out one step.
 *
 * Revert opens a confirmation listing every file it deletes (full paths, from
 * the server's reading of the run's record) and the project it changes;
 * nothing happens until its button is pressed.
 */
(function () {
    "use strict";

    const P = () => window.SegquantPages;
    const h = (...args) => P().h(...args);
    const icon = (...args) => P().icon(...args);

    const COLORS = {
        cells: [56, 189, 248], nuclei: [250, 204, 21], delete: [248, 113, 113],
        merge: [74, 222, 128], split: [167, 139, 250],
        // Orange: the complement of the blue nuclear stain and the white outlines.
        picked: [255, 140, 26],
    };
    const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
    const NOUN = { cells: ["cell", "cells"], nuclei: ["nucleus", "nuclei"] };
    const MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");
    const MOD = MAC ? "⌘" : "Ctrl+";

    const TOOLS = [
        { id: "select", icon: "fas fa-arrow-pointer", label: "Select: hover a cell for its measurements, click it or drag round cells to pick them" },
        { id: "pan", icon: "fas fa-hand", label: "Pan" },
        { id: "freehand", icon: "fas fa-pen-nib", label: "Add: draw an outline freehand" },
        { id: "split", icon: "fas fa-scissors", label: "Split one object" },
        { id: "delete", icon: "fas fa-trash-can", label: "Delete objects" },
        { id: "merge", icon: "fas fa-object-group", label: "Merge touching objects" },
    ];
    const HINTS = {
        select: `Hover a cell for its measurements. Click to pick it, or drag round an area to pick every cell mostly inside it (Shift adds more). Delete removes what is picked; Space and drag moves the image. ${MOD}Z undoes.`,
        pan: "Drag to move the image. Hover a cell for its measurements.",
        freehand: "Press and drag round the object the model missed, then let go.",
        split: "Click inside the object to split: that is its first part. Click once more inside it for each further part, then Split (or Enter).",
        delete: `Click an object to delete it, or drag round an area to delete every object mostly inside it, at once. ${MOD}Z undoes.`,
        merge: "Click two or more touching objects, then Merge (or Enter).",
    };
    //: Tools under which hovering a cell shows its card.
    const HOVER_TOOLS = new Set(["select", "pan", "delete", "merge", "split"]);
    //: How long the pointer rests before a hover asks the server (ms).
    const HOVER_MS = 70;
    //: Ids past the table's largest that are still drawn (objects drawn since it was measured).
    const LUT_HEADROOM = 65536;
    // Screen pixels: freehand wobble kept, a stray press (QcFreehand's).
    const SIMPLIFY_PX = 1.5;
    const MIN_AREA_PX = 36;
    //: Tools under which a drag draws an area: Select picks what is inside, Delete deletes it.
    const AREA_TOOLS = new Set(["select", "delete"]);

    class SegquantEdit {
        constructor(controller) {
            this.c = controller;
            this.ctx = controller.ctx;
            this.key = `plexora:segquant-edit:${this.ctx.datasource}`;
            this.s = {
                jobId: null, tool: "select", target: null, pending: [], redo: [], picked: [], picking: null,
                info: null, busy: false, error: null, last: null, note: null,
            };
            this.handlers = [];
            this.stroke = null;     // [[x, y]] a freehand stroke
            this.area = null;       // [[x, y]] an area drawn with Select or Delete
            this.spaceHeld = false;
            this.overlay = null;
            this.bar = null;
            this.armed = false;
            this.revertModal = null;
            this.tip = null;
            this.tipSeq = 0;
            this.restore();
        }

        // -- the server ----------------------------------------------------------

        async send(method, path, body) {
            const init = { method, headers: {} };
            if (body !== undefined) {
                init.headers["Content-Type"] = "application/json";
                init.body = JSON.stringify({ datasource: this.ctx.datasource, ...body });
            }
            const response = await fetch(this.ctx.url(`plugins/segquant/${path}`), init);
            let data = null;
            try { data = await response.json(); } catch (_) { data = null; }
            if (!response.ok) {
                const error = new Error(data?.error || `${response.status} ${response.statusText}`);
                error.status = response.status;
                error.data = data;
                throw error;
            }
            return data;
        }

        job() { return this.c.state.job; }

        /** What the server says about correcting the run on the Review page; once per run. */
        async load(force = false) {
            const job = this.job();
            if (!job?.id || job.state !== "done") return;
            if (!force && this.s.info?.jobId === job.id) return;
            if (this.loading === job.id && !force) return;
            this.loading = job.id;
            try {
                this.s.info = await this.send("GET", `api/edit/${encodeURIComponent(job.id)}`);
                if (this.s.jobId !== job.id) {
                    // A draft belongs to its run.
                    Object.assign(this.s, { jobId: job.id, pending: [], redo: [], picked: [], picking: null, last: null, error: null });
                    this.saveDraft();
                }
                if (this.s.info.saving) this.watchSaving();
            } catch (error) {
                // Kept for this run, so the page does not ask again on every redraw.
                this.s.info = { jobId: job.id, editable: false, reason: `Correction is not available: ${error.message}`, applied: [] };
            } finally {
                this.loading = null;
                this.sync();
                this.c.render();
            }
        }

        // -- draft ------------------------------------------------------------------

        saveDraft() {
            const s = this.s;
            const draft = { jobId: s.jobId, tool: s.tool, target: s.target, pending: s.pending, redo: s.redo,
                last: s.last, error: s.error };
            try { localStorage.setItem(this.key, JSON.stringify(draft)); } catch (_) { /* full or off */ }
        }

        restore() {
            let draft = null;
            try { draft = JSON.parse(localStorage.getItem(this.key) || "null"); } catch (_) { draft = null; }
            if (!draft) return;
            for (const k of ["jobId", "tool", "target", "pending", "redo", "last", "error"]) {
                if (draft[k] !== undefined) this.s[k] = draft[k];
            }
            if (!Array.isArray(this.s.redo)) this.s.redo = [];
            if (!TOOLS.some((t) => t.id === this.s.tool)) this.s.tool = "select";
        }

        reset() {
            Object.assign(this.s, { jobId: null, pending: [], redo: [], picked: [], picking: null, last: null, error: null, note: null });
            this.saveDraft();
        }

        // -- on and off ---------------------------------------------------------------

        /** On while the Review step shows a finished run of this project that can be corrected. */
        isActive() {
            const job = this.job();
            const info = this.s.info;
            return Boolean(this.c.state.step === "review" && !this.hidden && !this.c.train?.open && job?.id
                && job.state === "done" && info?.jobId === job.id && info.editable && !info.reverted
                && this.s.jobId === job.id);
        }

        /** Arm or disarm to match the page; called after every change of step or run. */
        sync() {
            if (this.isActive()) this.arm();
            else this.disarm();
        }

        arm() {
            if (this.armed) { this.paint(); return; }
            this.armed = true;
            const targets = this.s.info?.targets || ["cells"];
            if (!targets.includes(this.s.target)) this.s.target = targets[0];
            if (!this.overlay) {
                this.overlay = this.ctx.layers?.addOverlay?.({ id: "edits", kind: "shapes", draw: (opts) => this.draw(opts) }) || null;
            }
            this.overlay?.setVisible?.(true);
            if (!this.bar && window.PlexoraDrawBar) {
                this.bar = new window.PlexoraDrawBar({
                    id: "sq_edit_bar", buttonId: "sq_edit_tool", label: "Correct the masks", tools: TOOLS,
                    onTool: (tool) => this.pick(tool),
                    onCategory: () => this.toggleTarget(),
                    onDone: () => this.apply(),
                });
            }
            this.bar?.show();
            this.renderBar();
            this.listen();
            this.applyCursor();
            // This plugin's own cell layer is drawn only when asked (cellLayerOnDemand).
            Promise.resolve(this.ctx.layers?.showCells?.()).then(() => this.paint());
            this.requestPreview();
            this.paint();
        }

        disarm() {
            if (!this.armed) return;
            this.armed = false;
            this.cancelStroke();
            this.unlisten();
            this.hideTip();
            this.bar?.hide();
            this.overlay?.setVisible?.(false);
            this.setCursor("");
            // Every cell drawn again, as core draws them.
            this.ctx.layers?.setColorLUT?.("cells", null);
        }

        onShow() { this.hidden = false; this.sync(); }
        onHide() { this.hidden = true; this.disarm(); }

        teardown() {
            this.disarm();
            this.bar?.destroy?.();
            this.bar = null;
            this.overlay?.remove?.();
            this.overlay = null;
            this.tip?.remove();
            this.tip = null;
            this.closeModal();
        }

        renderBar() {
            if (!this.bar) return;
            const t = this.s.target || "cells";
            this.bar.render(this.s.tool, () => this.s.busy);
            this.bar.setCategory({ words: `Draw ${NOUN[t][1]}`, color: rgba(COLORS[t], 1) });
        }

        pick(tool) {
            if (this.s.busy) return;
            this.cancelStroke();
            this.s.picking = null;
            this.s.tool = tool;
            this.s.note = null;
            if (!HOVER_TOOLS.has(tool)) this.hideTip();
            this.saveDraft();
            this.renderBar();
            this.applyCursor();
            this.invalidate();
            this.c.render();
        }

        toggleTarget() {
            const targets = this.s.info?.targets || ["cells"];
            if (targets.length < 2) {
                this.say(this.s.info?.grown ? "This run's cells grow from its nuclei: draw the nucleus, and the cell it is in is grown again from it."
                    : `This run has ${NOUN[targets[0]][1]} only.`, true);
                return;
            }
            this.s.target = targets[(targets.indexOf(this.s.target) + 1) % targets.length];
            if (this.s.tool !== "freehand") this.s.tool = "freehand";
            this.saveDraft();
            this.renderBar();
            this.applyCursor();
            this.c.render();
        }

        /** A short line under the bar (core's note); refusals in amber. */
        say(text, warn = false) {
            this.s.note = { text, warn };
            if (this.bar) this.bar.confirm(text, { warn });
        }

        // -- the colour table: what is drawn of the run's own cells --------------------------

        /** Ids an edit waiting to be saved takes off the image (its result is drawn instead). */
        hiddenIds() {
            const out = new Set();
            for (const p of this.s.pending) {
                if (p.kind === "delete" || p.kind === "merge") (p.ids || []).forEach((i) => out.add(i));
                else if (p.kind === "split") out.add(p.id);
            }
            return out;
        }

        paint() {
            if (!this.armed) return;
            const layers = this.ctx.layers;
            const hidden = new Set([...this.hiddenIds(), ...(this.previewNow()?.hide || [])]);
            const picked = this.s.picked;
            let top = Number(this.s.info?.maxId) || 0;
            for (const i of [...hidden, ...picked]) if (i > top) top = i;
            if (!top) { layers?.setColorLUT?.("cells", null); this.invalidate(); return; }
            const maxId = top + LUT_HEADROOM;
            const colors = new Uint8Array((maxId + 1) * 4);
            colors.fill(255);
            colors[3] = 0;                                   // 0 is the background
            for (const i of hidden) colors[i * 4 + 3] = 0;
            for (const i of picked) {
                if (hidden.has(i)) continue;
                colors.set([...COLORS.picked, 255], i * 4);
            }
            layers?.setColorLUT?.("cells", { colors, maxId });
            this.invalidate();
        }

        // -- the pointer -----------------------------------------------------------------

        viewer() { return this.ctx.viewer?.viewer || null; }

        listen() {
            const viewer = this.viewer();
            if (!viewer || this.handlers.length) return;
            const on = (name, fn) => { viewer.addHandler(name, fn); this.handlers.push([name, fn]); };
            on("canvas-press", (e) => this.press(e));
            on("canvas-drag", (e) => this.dragging(e));
            on("canvas-drag-end", (e) => this.dragEnd(e));
            on("canvas-click", (e) => this.click(e));
            on("canvas-double-click", (e) => this.doubleClick(e));
            on("animation-start", () => this.hideTip());
            this.onMove = (e) => this.move(e);
            this.onLeave = () => { clearTimeout(this.hoverTimer); this.hideTip(); };
            this.onKeyDown = (e) => this.keyDown(e);
            this.onKeyUp = (e) => {
                if (e.key === " ") { this.spaceHeld = false; this.applyCursor(); }
                if (e.key === "Shift") this.setTipAll(false);
            };
            viewer.canvas?.addEventListener("pointermove", this.onMove);
            viewer.canvas?.addEventListener("pointerleave", this.onLeave);
            document.addEventListener("keydown", this.onKeyDown);
            document.addEventListener("keyup", this.onKeyUp);
        }

        unlisten() {
            const viewer = this.viewer();
            for (const [name, fn] of this.handlers) viewer?.removeHandler(name, fn);
            this.handlers = [];
            viewer?.canvas?.removeEventListener("pointermove", this.onMove);
            viewer?.canvas?.removeEventListener("pointerleave", this.onLeave);
            document.removeEventListener("keydown", this.onKeyDown);
            document.removeEventListener("keyup", this.onKeyUp);
            clearTimeout(this.hoverTimer);
            this.spaceHeld = false;
        }

        setCursor(cursor) { const v = this.viewer(); if (v?.canvas) v.canvas.style.cursor = cursor; }

        applyCursor() {
            if (!this.armed) return;
            const t = this.s.tool;
            this.setCursor(this.spaceHeld || t === "pan" ? "" : this.s.busy ? "progress"
                : t === "freehand" ? "crosshair" : t === "select" ? "default" : "pointer");
        }

        /** Screen position -> full-resolution image pixel (QcFreehand.toImage). */
        toImage(position) {
            const viewer = this.viewer();
            const item = viewer?.world?.getItemAt(0);
            if (!item) return null;
            if (item.source && typeof item.source.getImagePixel === "function") {
                const [x, y] = item.source.getImagePixel(item, position);
                return [x, y];
            }
            const vp = window.PlexoraViewTransform ? window.PlexoraViewTransform.pointFromPixel(viewer, position)
                : viewer.viewport.pointFromPixel(position);
            const p = item.viewportToImageCoordinates(vp);
            const scale = 2 ** (this.ctx.config?.extraZoomLevels || 0);
            return [p.x / scale, p.y / scale];
        }

        imagePerScreen() {
            try {
                const viewer = this.viewer();
                const zoom = viewer.world.getItemAt(0).viewportToImageZoom(viewer.viewport.getZoom(true));
                return zoom > 0 ? (2 ** -(this.ctx.config?.extraZoomLevels || 0)) / zoom : 1;
            } catch (_) { return 1; }
        }

        live() { return this.armed && !this.spaceHeld && !this.s.busy; }

        press(e) {
            this.area = null;
            if (!this.live()) return;
            const tool = this.s.tool;
            if (tool !== "freehand" && !(AREA_TOOLS.has(tool) && !this.s.picking)) return;
            const point = this.toImage(e.position);
            if (!point) return;
            if (tool === "freehand") this.stroke = [point];
            else this.area = { points: [point], add: Boolean(e.shift || e.originalEvent?.shiftKey) };
        }

        dragging(e) {
            this.hideTip();
            if (!this.live()) return;
            const line = this.s.tool === "freehand" ? this.stroke
                : AREA_TOOLS.has(this.s.tool) ? this.area?.points : null;
            if (!line) return;
            e.preventDefaultAction = true;
            const point = this.toImage(e.position);
            if (point) { line.push(point); this.invalidate(); }
        }

        dragEnd(e) {
            const scale = this.imagePerScreen();
            const tidy = (line) => simplify(dedupe(line, scale * 0.75), scale * SIMPLIFY_PX);
            if (this.area && AREA_TOOLS.has(this.s.tool)) {
                e.preventDefaultAction = true;
                const { points, add } = this.area;
                this.cancelArea();
                const tidied = tidy(points);
                if (tidied.length >= 3 && Math.abs(area(tidied)) >= MIN_AREA_PX * scale * scale) this.pickWithin(tidied, add);
                return;
            }
            if (this.s.tool !== "freehand" || !this.stroke) return;
            e.preventDefaultAction = true;
            const points = tidy(this.stroke);
            this.cancelStroke();
            this.finishOutline(points);
        }

        click(e) {
            if (e.quick) this.cancelArea();
            if (!this.live() || this.s.tool === "pan") return;
            if (this.s.tool === "freehand") {
                if (e.quick && this.stroke) this.cancelStroke();
                return;
            }
            if (!e.quick) return;
            e.preventDefaultAction = true;   // a click here is an edit, not a zoom
            const point = this.toImage(e.position);
            if (!point) return;
            if (this.s.tool === "select") return this.selectAt(point, Boolean(e.shift || e.originalEvent?.shiftKey));
            this.pickAt(point);
        }

        doubleClick(e) {
            if (!this.live() || this.s.tool === "pan") return;
            e.preventDefaultAction = true;   // a double click here is not a zoom
        }

        move(e) {
            if (!window.OpenSeadragon) return;
            const rect = this.viewer().canvas.getBoundingClientRect();
            const point = this.toImage(new window.OpenSeadragon.Point(e.clientX - rect.left, e.clientY - rect.top));
            if (!HOVER_TOOLS.has(this.s.tool) || e.buttons || !point) return;
            this.tipAt = [e.clientX, e.clientY];
            if (this.tip && !this.tip.hidden) this.placeTip();
            clearTimeout(this.hoverTimer);
            this.hoverTimer = setTimeout(() => this.hoverAt(point), HOVER_MS);
        }

        keyDown(e) {
            if (!this.armed) return;
            const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName) || document.activeElement?.isContentEditable;
            if (typing || this.revertModal) return;
            if (e.key === "Shift") { this.setTipAll(true); return; }
            const mod = e.ctrlKey || e.metaKey;
            const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
            if (mod && !e.altKey && (key === "z" || key === "y")) {
                e.preventDefault();
                if (key === "y" || e.shiftKey) this.redo(); else this.undo();
                return;
            }
            if (mod || e.altKey) return;
            if (e.key === " " && this.s.tool !== "pan") {
                e.preventDefault();
                if (!this.spaceHeld) { this.spaceHeld = true; this.hideTip(); this.applyCursor(); }
            } else if (e.key === "Escape") {
                if (this.stroke) { e.preventDefault(); this.cancelStroke(); }
                else if (this.area) { e.preventDefault(); this.cancelArea(); }
                else if (this.s.picking) { e.preventDefault(); this.cancelPicking(); }
                else if (this.s.picked.length) { e.preventDefault(); this.setPicked([]); }
                else if (this.s.tool !== "select") { e.preventDefault(); this.pick("select"); }
            } else if (e.key === "Enter") {
                if (this.s.picking) { e.preventDefault(); this.confirmPicking(); }
            } else if ((e.key === "Delete" || e.key === "Backspace") && this.s.picked.length) {
                e.preventDefault();
                this.deletePicked();
            }
        }

        cancelStroke() {
            if (!this.stroke) return;
            this.stroke = null;
            this.invalidate();
        }

        cancelArea() {
            if (!this.area) return;
            this.area = null;
            this.invalidate();
        }

        // -- the hover card -------------------------------------------------------------------

        async hoverAt(point) {
            if (!this.armed || this.spaceHeld) return;
            const seq = ++this.tipSeq;
            let found;
            try {
                found = await this.send("GET", `api/edit/${encodeURIComponent(this.s.jobId)}/cell?x=${point[0]}&y=${point[1]}`);
            } catch (_) {
                return;
            }
            if (seq !== this.tipSeq || !this.armed) return;
            if (!found?.id) { this.hideTip(); return; }
            this.showTip(found);
        }

        showTip(cell) {
            if (!this.tip) {
                this.tip = h("div", { class: "sq-tip", role: "tooltip" });
                document.body.appendChild(this.tip);
            }
            const fmt = P().fmtCount;
            const num = (v, digits = 0) => (v == null ? "?" : Number(v).toLocaleString(undefined, { maximumFractionDigits: digits }));
            const unit = cell.units === "px" ? "px²" : "µm²";
            const hidden = this.hiddenIds().has(cell.id);
            const picked = this.s.picked.includes(cell.id);
            const rows = [];
            if (cell.x != null) rows.push(h("div", { class: "sq-tip-row" }, h("span", { text: "Position" }), h("strong", { text: `${num(cell.x)}, ${num(cell.y)}` })));
            if (cell.area != null) rows.push(h("div", { class: "sq-tip-row" }, h("span", { text: "Area" }), h("strong", { text: `${num(cell.area, 1)} ${unit}` })));
            if (cell.nucleusCount != null || cell.nucleusArea != null) {
                const none = cell.nucleusCount === 0 || (cell.nucleusArea == null && cell.nucleusCount == null);
                rows.push(h("div", { class: "sq-tip-row" }, h("span", { text: "Nucleus" }),
                    h("strong", { text: none ? "none" : `${num(cell.nucleusArea, 1)} ${unit}${cell.nucleusCount > 1 ? ` · ${cell.nucleusCount}` : ""}` })));
            }
            // The server ranks every marker by where this cell sits among the
            // image's cells; the card shows the top few, Shift shows them all.
            const ranked = cell.markers || [];
            const limit = this.tipAll ? TIP_MARKERS_ALL : TIP_MARKERS;
            const markers = ranked.slice(0, limit);
            const more = ranked.length - markers.length;
            this.tipCell = cell;
            this.tip.classList.toggle("is-all", !!this.tipAll && markers.length > TIP_MARKERS);
            this.tip.replaceChildren(...[
                h("div", { class: "sq-tip-head" },
                    h("strong", { text: `Cell ${fmt(cell.id)}` }),
                    hidden ? h("span", { class: "sq-tip-tag is-warn", text: "Removed · not saved" })
                        : picked ? h("span", { class: "sq-tip-tag", text: "Picked" }) : null),
                rows.length ? h("div", { class: "sq-tip-rows" }, rows) : null,
                cell.inTable === false ? h("p", { class: "sq-tip-note", text: "Drawn after the table was measured." }) : null,
                markers.length ? h("div", { class: "sq-tip-markers" }, markers.map(([name, value, place]) =>
                    h("span", { class: "sq-tip-marker" },
                        h("span", { text: name }),
                        h("strong", { text: compact(value) }),
                        place == null ? null : h("em", { text: placeText(place) })))) : null,
                markers.length ? h("p", { class: "sq-tip-note" , text: more > 0
                    ? `${fmt(more)} more marker${more === 1 ? "" : "s"}${this.tipAll ? "" : " · hold Shift to see all"}`
                    : ranked.length > TIP_MARKERS ? "Brightest for this cell first" : "" }) : null,
            ].filter(Boolean));   // DOM replaceChildren writes a null as the text "null"
            this.tip.hidden = false;
            this.placeTip();
        }

        /** Shift held: the hover card lists every marker (up to TIP_MARKERS_ALL). */
        setTipAll(all) {
            if (this.tipAll === all) return;
            this.tipAll = all;
            if (this.tip && !this.tip.hidden && this.tipCell) this.showTip(this.tipCell);
        }

        placeTip() {
            if (!this.tip || !this.tipAt) return;
            const [x, y] = this.tipAt;
            const w = this.tip.offsetWidth || 200;
            const hgt = this.tip.offsetHeight || 80;
            const left = x + 16 + w > window.innerWidth ? x - 16 - w : x + 16;
            const top = y + 16 + hgt > window.innerHeight ? y - 16 - hgt : y + 16;
            this.tip.style.left = `${Math.max(4, left)}px`;
            this.tip.style.top = `${Math.max(4, top)}px`;
        }

        hideTip() {
            this.tipSeq += 1;
            if (this.tip) this.tip.hidden = true;
        }

        // -- Select and Delete --------------------------------------------------------------

        setPicked(ids) {
            this.s.picked = ids;
            // The shapes the overlay highlights: only the picked ones are kept.
            const shapes = this.pickedShapes || (this.pickedShapes = new Map());
            for (const id of [...shapes.keys()]) if (!ids.includes(id)) shapes.delete(id);
            this.paint();
            this.c.render();
        }

        /** The picked cell's pixels, for its highlight (the route Split and Merge read shapes from). */
        async fetchPickedShape(id, point) {
            const shapes = this.pickedShapes || (this.pickedShapes = new Map());
            if (shapes.has(id)) return;
            shapes.set(id, null);
            try {
                const found = await this.send("GET", `api/edit/${encodeURIComponent(this.s.jobId)}/at?x=${point[0]}&y=${point[1]}`);
                if (found?.id === id && this.s.picked.includes(id)) shapes.set(id, found.runs || null);
                else shapes.delete(id);
            } catch (_) {
                shapes.delete(id);     // the colour table still marks it
            }
            this.invalidate();
        }

        async selectAt(point, add) {
            let found;
            try {
                found = await this.send("GET", `api/edit/${encodeURIComponent(this.s.jobId)}/cell?x=${point[0]}&y=${point[1]}`);
            } catch (error) {
                this.say(error.message, true);
                return;
            }
            const id = found?.id;
            if (!id) { if (!add) this.setPicked([]); return; }
            if (this.hiddenIds().has(id)) {
                this.say(`Cell ${id} is taken off until you save; ${MOD}Z brings it back.`, true);
                return;
            }
            const now = this.s.picked;
            if (add) this.setPicked(now.includes(id) ? now.filter((i) => i !== id) : [...now, id]);
            else this.setPicked(now.length === 1 && now[0] === id ? [] : [id]);
            if (found) this.showTip(found);
            if (this.s.picked.includes(id)) this.fetchPickedShape(id, point);
        }

        /**
         * Every cell mostly inside a drawn area: picked with Select (Shift adds
         * to what is picked), deleted at once, as one edit, with Delete. Cells
         * another waiting edit has changed are left out.
         */
        async pickWithin(points, add) {
            const tool = this.s.tool;
            const jobId = this.s.jobId;
            let found;
            this.say("Finding the cells inside the area…");
            try {
                found = await this.send("POST", `api/edit/${encodeURIComponent(jobId)}/within`, {
                    points: points.map(([x, y]) => [Math.round(x * 100) / 100, Math.round(y * 100) / 100]),
                });
            } catch (error) {
                this.say(error.message, true);
                return;
            }
            if (this.s.jobId !== jobId || this.s.tool !== tool) return;
            const taken = new Set([...this.s.pending.flatMap(idsOf), ...this.hiddenIds(), ...(this.previewNow()?.hide || [])]);
            const ids = (found?.ids || []).filter((i) => !taken.has(i));
            const coarse = found?.coarse ? " (counted at a lower resolution: zoom in for the smallest cells)" : "";
            if (!ids.length) { this.say("No cells lie mostly inside that area.", true); return; }
            const many = ids.length === 1 ? `Cell ${ids[0]}` : `${P().fmtCount(ids.length)} cells`;
            if (tool === "delete") {
                this.queue({ kind: "delete", ids });
                this.say(`${many} deleted${coarse} · ${MOD}Z to undo`);
                return;
            }
            const now = add ? this.s.picked : [];
            this.setPicked([...new Set([...now, ...ids])]);
            this.say(`${many} picked${coarse} · Delete removes ${ids.length === 1 ? "it" : "them"}`);
        }

        deletePicked() {
            const hidden = this.hiddenIds();
            const ids = this.s.picked.filter((i) => !hidden.has(i));
            if (!ids.length) return;
            this.s.picked = [];
            this.queue({ kind: "delete", ids });
            this.say(`${ids.length === 1 ? `Cell ${ids[0]}` : `${ids.length} cells`} deleted · ${MOD}Z to undo`);
        }

        // -- Add -------------------------------------------------------------------------

        finishOutline(points) {
            if (points.length < 3) return;
            const scale = this.imagePerScreen();
            if (Math.abs(area(points)) < MIN_AREA_PX * scale * scale) return;
            const target = this.s.target || "cells";
            this.queue({ kind: "add", target, points: points.map(([x, y]) => [Math.round(x * 100) / 100, Math.round(y * 100) / 100]) });
        }

        /**
         * What the waiting outlines do to the mask, asked of the server for all
         * of them at once (it applies them in order, as Save does): the cells
         * it stops drawing and the cells as they will be -- a covered cell cut
         * back or gone; where cells grow from nuclei, the cell a nucleus is
         * drawn in regrown from it. Answers are kept by outline list, so ⌘Z
         * and ⌘⇧Z show theirs at once. Until an answer comes, outlines show as drawn.
         */
        requestPreview() {
            const adds = this.s.pending.filter((p) => p.kind === "add").map(({ target, points }) => ({ target, points }));
            const key = JSON.stringify(adds);
            this.previews = this.previews || new Map();
            if (!adds.length || !this.s.jobId || this.previews.has(key) || this.previewAsking === key) return;
            this.previewAsking = key;
            this.send("POST", `api/edit/${encodeURIComponent(this.s.jobId)}/preview`, { adds })
                .then((found) => {
                    this.previews.set(key, {
                        hide: new Set(found?.hide || []),
                        draw: (found?.draw || []).map((o) => ({ id: o.id, cells: outlineCells(o.runs) })),
                        nuclei: (found?.nuclei || []).map((runs) => outlineCells(runs)),
                        tooLarge: !!found?.tooLarge,
                    });
                    while (this.previews.size > 24) this.previews.delete(this.previews.keys().next().value);
                })
                .catch(() => {})
                .finally(() => {
                    if (this.previewAsking === key) this.previewAsking = null;
                    this.paint();
                    this.requestPreview();      // outlines drawn while it was asked
                });
        }

        /** The answer for the outlines waiting now, or null while it is asked. */
        previewNow() {
            const adds = this.s.pending.filter((p) => p.kind === "add");
            if (!adds.length) return null;
            const key = JSON.stringify(adds.map(({ target, points }) => ({ target, points })));
            const found = this.previews?.get(key);
            return found && !found.tooLarge ? found : null;
        }

        // -- Split, Delete, Merge --------------------------------------------------------------

        async pickAt(point) {
            const s = this.s;
            const tool = s.tool;
            // A seed inside the object being split needs no lookup.
            if (tool === "split" && s.picking?.kind === "split") {
                if (!inside(s.picking.runs, point)) {
                    this.say(`Seeds go inside object ${s.picking.id}. Escape starts again.`, true);
                    return;
                }
                s.picking.seeds.push(round(point));
                this.invalidate();
                this.c.render();
                return;
            }
            let found;
            try {
                found = await this.send("GET", `api/edit/${encodeURIComponent(s.jobId)}/at?x=${point[0]}&y=${point[1]}`);
            } catch (error) {
                this.say(error.message, true);
                return;
            }
            if (!found?.id) { this.say("No object there.", true); return; }
            if (s.tool !== tool) return;
            const taken = s.pending.findIndex((p) => idsOf(p).includes(found.id));
            if (taken >= 0) {
                this.say(`Object ${found.id} is already changed (edit ${taken + 1}); ${MOD}Z or its × takes that back.`, true);
                return;
            }
            if (tool === "delete") {
                this.queue({ kind: "delete", ids: [found.id] });
                return;
            }
            if (tool === "split") {
                s.picking = { kind: "split", id: found.id, runs: found.runs, seeds: [round(point)] };
                if (found.partial) this.say("Only part of this object is shown here; zoom out to see all of it.", true);
            } else if (tool === "merge") {
                const pick = s.picking?.kind === "merge" ? s.picking : { kind: "merge", ids: [], shapes: {} };
                const at = pick.ids.indexOf(found.id);
                if (at >= 0) {
                    pick.ids.splice(at, 1);
                    delete pick.shapes[found.id];
                } else {
                    if (pick.ids.length && !touches(found.runs, pick.ids.map((i) => pick.shapes[i]))) {
                        this.say(`Object ${found.id} does not touch the others; merge only objects that touch.`, true);
                        return;
                    }
                    pick.ids.push(found.id);
                    pick.shapes[found.id] = found.runs;
                }
                s.picking = pick.ids.length ? pick : null;
            }
            this.invalidate();
            this.c.render();
        }

        confirmPicking() {
            const p = this.s.picking;
            if (!p) return;
            if (p.kind === "split") {
                if (p.seeds.length < 2) { this.say("Click once more inside the object for its second part.", true); return; }
                this.s.picking = null;
                this.queue({ kind: "split", id: p.id, seeds: p.seeds, parts: splitParts(p.runs, p.seeds) });
            } else if (p.kind === "merge") {
                if (p.ids.length < 2) { this.say("Click a second object that touches it.", true); return; }
                this.s.picking = null;
                this.queue({ kind: "merge", ids: p.ids.slice(), shape: Object.values(p.shapes).flat() });
            }
        }

        cancelPicking() { this.s.picking = null; this.invalidate(); this.c.render(); }

        queue(edit) {
            this.s.pending.push(edit);
            this.s.redo = [];
            const taken = new Set(idsOf(edit));
            this.s.picked = this.s.picked.filter((i) => !taken.has(i));
            this.s.error = null;
            this.changed();
        }

        undo() {
            if (this.s.busy) return;
            if (this.stroke) { this.cancelStroke(); return; }
            if (this.s.picking) { this.cancelPicking(); return; }
            const edit = this.s.pending.pop();
            if (!edit) { this.say("Nothing to undo.", true); return; }
            this.s.redo.push(edit);
            this.say(`Undone: ${editText(edit)}`);
            this.changed();
        }

        redo() {
            if (this.s.busy) return;
            const edit = this.s.redo.pop();
            if (!edit) { this.say("Nothing to redo.", true); return; }
            this.s.pending.push(edit);
            this.say(`Redone: ${editText(edit)}`);
            this.changed();
        }

        remove(index) {
            const [edit] = this.s.pending.splice(index, 1);
            if (edit) this.s.redo = [];
            this.changed();
        }

        discard() {
            this.s.pending = [];
            this.s.redo = [];
            this.s.picking = null;
            this.changed();
        }

        changed() {
            this.requestPreview();
            this.saveDraft();
            this.paint();
            this.c.render();
        }

        // -- Save ------------------------------------------------------------------------------

        async apply() {
            const s = this.s;
            if (s.busy) return;
            if (!s.pending.length) { this.say("Nothing to save: every change is in the files."); return; }
            s.busy = true;
            s.error = null;
            this.hideTip();
            this.renderBar();
            this.applyCursor();
            this.c.render();
            if (this.bar) this.bar.confirm("Saving…", { busy: true });
            const edits = s.pending.map(({ parts, shape, ...rest }) => rest);
            try {
                const result = await this.send("POST", `api/edit/${encodeURIComponent(s.jobId)}/apply`, { edits });
                const done = result.applied === result.of;
                s.last = { counts: result.counts, cells: result.cells, quantified: result.quantified,
                    seconds: result.seconds, at: Date.now(), partial: done ? null : result.error,
                    measureError: result.measureError || null };
                // Every call went in: nothing waits. A later call refused: the outlines of its target still wait.
                if (done) s.pending = [];
                else {
                    const applied = new Set((result.calls || []).map((call) => call.addTarget).filter(Boolean));
                    s.pending = s.pending.filter((p) => p.kind === "add" && !applied.has(p.target));
                    s.error = result.error;
                }
                s.redo = [];
                s.picked = [];
                if (result.measureError) s.error = `The masks changed, but measuring them again failed: ${result.measureError}`;
                this.saveDraft();
                if (this.bar) this.bar.confirm(`Saved: ${countText(result.counts) || "no change"}`);
                this.reloadMask();
            } catch (error) {
                if (this.c.licenceRefused?.(error)) return;
                s.error = error.message;
                this.saveDraft();
                if (this.bar) this.bar.clearNote();
            } finally {
                s.busy = false;
                this.renderBar();
                this.applyCursor();
                await this.load(true);
                this.paint();
                this.c.render();
            }
        }

        /** The files changed under the same paths: core fetches the mask's tiles again. */
        reloadMask() {
            const manager = this.ctx.viewer?.viewerManagerVMain;
            if (manager?.reloadLabelLayer) manager.reloadLabelLayer(Date.now());
            else setTimeout(() => window.location.reload(), 1500);  // an older core: the page, as before
        }

        /** A save another tab (or a reload mid-save) started: wait for it to end. */
        watchSaving() {
            clearTimeout(this.savingTimer);
            this.savingTimer = setTimeout(async () => {
                const job = this.job();
                if (!job?.id) return;
                try {
                    const info = await this.send("GET", `api/edit/${encodeURIComponent(job.id)}`);
                    this.s.info = info;
                    if (info.saving) this.watchSaving();
                    else { this.reloadMask(); this.paint(); }
                    this.c.render();
                } catch (_) { /* the page asks again when it is drawn */ }
            }, 1500);
        }

        // -- Undo all corrections ----------------------------------------------------------------

        openRestore() {
            const kept = this.s.info?.original;
            if (!kept || kept.gone) return;
            this.modalState = { kind: "restore", busy: false, error: null };
            this.showModal();
        }

        async doRestore() {
            const m = this.modalState;
            const job = this.job();
            if (!m || m.busy || !job?.id) return;
            m.busy = true;
            m.error = null;
            this.drawModal();
            try {
                await this.send("POST", `api/edit/${encodeURIComponent(job.id)}/restore`, { confirm: true });
                Object.assign(this.s, { pending: [], redo: [], picked: [], last: null, error: null });
                this.saveDraft();
                this.closeModal();
                this.reloadMask();
                await this.load(true);
                this.say("Back to the mask from before the corrections");
            } catch (error) {
                m.busy = false;
                m.error = error.message;
                this.drawModal();
            }
            this.c.render();
        }

        // -- drawing ---------------------------------------------------------------------------

        invalidate() { this.overlay?.invalidate?.(); }

        /**
         * How the cell layer draws an outline now, so a waiting edit's cells look
         * like the mask's. width, in image pixels: one pixel of the label tiles
         * drawn now -- a whole image pixel up to full resolution, 1/2 .. 1/16 of
         * one on the magnified levels past it (about 3 device pixels at every
         * zoom); one device pixel when no label tile is drawn. alpha: the
         * layer's opacity times OUTLINE_ALPHA.
         */
        outlineLook(px) {
            const world = this.viewer()?.world;
            let mag = 0;
            let alpha = null;
            for (let i = 0; world && i < world.getItemCount(); i++) {
                const item = world.getItemAt(i);
                if (!item?.source?.toLabelCrop) continue;
                alpha = Math.max(alpha ?? 0, item.getOpacity?.() ?? 1);
                for (const drawn of item._lastDrawn || []) mag = Math.max(mag, (drawn.tile || drawn)._labelCrop?.mag || 1);
            }
            const width = mag ? 1 / mag : px / (window.devicePixelRatio || 1);
            return { width: Math.min(1, width), alpha: (alpha ?? 1) * OUTLINE_ALPHA };
        }

        draw(opts) {
            const g = opts.context;
            if (!g || !this.armed) return;
            const px = opts.px || 1;
            const fill = (runs, color, alpha) => {
                if (!runs) return;
                g.fillStyle = rgba(color, alpha);
                for (const [y, x0, x1] of runs) g.fillRect(x0, y, x1 - x0, 1);
            };
            // An object's edge as the mask's own outlines draw it: inside its boundary
            // pixels, as wide as one pixel of the mask tiles on screen now.
            const { width: w, alpha } = this.outlineLook(px);
            const outline = (cells, color) => drawOutline(g, cells, w, rgba(color || OUTLINE, alpha));
            const edge = (runs) => { if (runs?.length) outline(outlineCells(runs)); };
            const dot = (x, y, color) => {
                g.beginPath();
                g.arc(x, y, 4 * px, 0, Math.PI * 2);
                g.fillStyle = rgba(color, 1);
                g.fill();
                g.lineWidth = 1.5 * px;
                g.strokeStyle = "rgba(5,7,10,0.9)";
                g.stroke();
            };
            const path = (points, color, closed, dashed = false) => {
                if (!points?.length) return;
                g.save();
                g.beginPath();
                g.moveTo(points[0][0], points[0][1]);
                for (const [x, y] of points.slice(1)) g.lineTo(x, y);
                if (closed) { g.closePath(); g.fillStyle = rgba(color, 0.18); g.fill(); }
                g.lineWidth = 1.5 * px;
                g.strokeStyle = closed ? "rgba(255,255,255,0.95)" : rgba(color, 0.95);
                if (dashed) g.setLineDash([5 * px, 4 * px]);
                g.stroke();
                g.restore();
            };
            // What the waiting edits give: drawn as the mask will draw it once saved,
            // with a faint tint saying it is not saved yet.
            const shown = this.previewNow();
            if (shown) {
                const hidden = this.hiddenIds();     // deleted, merged or split: that edit draws them
                for (const item of shown.draw) if (!hidden.has(item.id)) outline(item.cells);
                for (const cells of shown.nuclei) outline(cells, COLORS.nuclei);
            }
            this.s.pending.forEach((p) => {
                if (p.kind === "add") { if (!shown) path(p.points, COLORS[p.target] || COLORS.cells, true); }
                else if (p.kind === "merge" && p.shape) { fill(p.shape, COLORS.merge, 0.16); edge(p.shape); }
                else if (p.kind === "split" && p.parts) {
                    p.parts.forEach((part, i) => { fill(part, i % 2 ? COLORS.split : COLORS.cells, 0.16); edge(part); });
                }
            });
            // Picked cells: an orange tint and a ring on their pixel edges, a
            // constant width on screen, over a dark edge so it reads on bright tissue.
            const hidden = this.hiddenIds();
            for (const id of this.s.picked) {
                const runs = !hidden.has(id) ? this.pickedShapes?.get(id) : null;
                if (!runs?.length) continue;
                fill(runs, COLORS.picked, 0.28);
                const segments = edgeSegments(runs);
                g.save();
                g.lineCap = "square";
                g.beginPath();
                for (const [x0, y0, x1, y1] of segments) { g.moveTo(x0, y0); g.lineTo(x1, y1); }
                g.lineWidth = 4.5 * px;
                g.strokeStyle = "rgba(5,7,10,0.75)";
                g.stroke();
                g.lineWidth = 2.5 * px;
                g.strokeStyle = rgba(COLORS.picked, 1);
                g.stroke();
                g.restore();
            }
            const pick = this.s.picking;
            if (pick?.kind === "merge") pick.ids.forEach((i) => fill(pick.shapes[i], COLORS.merge, 0.35));
            if (pick?.kind === "split") {
                fill(pick.runs, COLORS.split, 0.3);
                pick.seeds.forEach(([x, y]) => dot(x, y, COLORS.split));
            }
            if (this.stroke) {
                const color = COLORS[this.s.target] || COLORS.cells;
                path(this.stroke, color, false, true);
            }
            if (this.area?.points.length > 1) {
                path(this.area.points, this.s.tool === "delete" ? COLORS.delete : COLORS.picked, false, true);
            }
        }

        // -- the Review page's parts -----------------------------------------------------------------

        /** The corrections block on the Review page: the tool in hand, what is picked, what waits. */
        reviewSection(ui) {
            const info = this.s.info;
            const job = this.job();
            if (!job || job.state !== "done") return [];
            if (!info || info.jobId !== job.id) { this.load(); return []; }
            if (info.reverted) return [];
            queueMicrotask(() => this.sync());
            const s = this.s;
            const out = [ui.rule()];
            const n = s.pending.length;
            out.push(ui.caption("pen-to-square", "Corrections", n ? ui.pill(`${n} not saved`) : info.applied?.length ? ui.pill(`${info.applied.length} saved`) : null));
            if (!info.editable) {
                out.push(ui.card("sq-card-pad", h("p", { class: "sq-note", text: info.reason || "This run cannot be corrected here." })));
                return out;
            }
            if (info.saving || s.busy) out.push(ui.notice("", "Saving the corrections: the masks, then the changed cells measured again…"));
            else if (s.last && !n && !s.error) {
                const c = s.last.counts || {};
                out.push(ui.notice("ok", `Saved: ${countText(c) || "no change"}. ${s.last.cells != null ? `${P().fmtCount(s.last.cells)} cells now; ` : ""}`
                    + (s.last.quantified === "update" ? "only the changed cells were measured again." : "the table was measured again.")));
            }
            if (s.error) out.push(ui.notice("error", s.error));

            const tool = TOOLS.find((t) => t.id === s.tool) || TOOLS[0];
            const target = s.target || "cells";
            const what = s.tool === "freehand" ? `Add a ${NOUN[target][0]}` : tool.label.split(":")[0];
            out.push(ui.card("sq-card-pad sq-edit-tool",
                h("div", { class: "sq-edit-tool-head" }, icon(tool.icon.split(" ").pop().replace("fa-", ""), "sq-prow-icon"), h("strong", { text: what })),
                h("p", { class: "sq-note", text: HINTS[s.tool] }),
                info.grown && s.tool === "freehand"
                    ? h("p", { class: "sq-note", text: "This run's cells grow from its nuclei: draw the nucleus, and the cell it is in is grown again from it." }) : null,
                this.pickedRow(ui),
                this.pickingRow(ui)));

            if (n) {
                out.push(h("div", { class: "sq-edit-list" }, s.pending.map((p, i) => h("div", { class: "sq-item" },
                    h("span", { class: "sq-item-main sq-edit-item" },
                        h("span", { class: `sq-item-icon sq-edit-kind is-${p.kind === "add" ? p.target : p.kind}` }, icon(KIND_ICON[p.kind])),
                        h("span", { class: "sq-item-text" }, h("strong", { text: `${i + 1}. ${editText(p)}` }), h("span", { text: editDetail(p) }))),
                    h("button", { type: "button", class: "sq-icon-button", title: "Take it back", "aria-label": "Take this edit back",
                        disabled: s.busy, onclick: () => this.remove(i) }, icon("xmark"))))));
            }
            out.push(h("div", { class: "sq-meta-row sq-edit-undo" },
                h("span", { class: "sq-edit-undo-buttons" },
                    ui.action(`Undo · ${MOD}Z`, () => this.undo(), { disabled: s.busy || (!n && !s.picking) }),
                    ui.action("Redo", () => this.redo(), { disabled: s.busy || !s.redo.length })),
                this.restoreLink(ui)));
            return out;
        }

        /** The footer while corrections wait: Discard and Save. Null when none wait. */
        footer(ui) {
            const s = this.s;
            if (!this.isActive() || (!s.pending.length && !s.busy && !s.info?.saving)) return null;
            const n = s.pending.length;
            const busy = s.busy || Boolean(s.info?.saving);
            return [
                ui.button("Discard", () => this.discard(), { lead: "xmark", disabled: busy || !n }),
                ui.button(busy ? "Saving…" : `Save ${n} change${n === 1 ? "" : "s"}`, () => this.apply(),
                    { primary: true, lead: busy ? null : "check", disabled: busy || !n }),
            ];
        }

        pickedRow(ui) {
            const picked = this.s.picked;
            if (!picked.length || this.s.picking) return null;
            return h("div", { class: "sq-edit-picking" },
                h("span", { class: "sq-note", text: picked.length === 1 ? `Cell ${P().fmtCount(picked[0])} picked` : `${picked.length} cells picked` }),
                ui.button("Clear", () => this.setPicked([])),
                ui.button("Delete", () => this.deletePicked(), { primary: true, lead: "trash-can" }));
        }

        pickingRow(ui) {
            const p = this.s.picking;
            if (!p) return null;
            if (p.kind === "split") {
                return h("div", { class: "sq-edit-picking" },
                    h("span", { class: "sq-note", text: `Object ${p.id}: ${p.seeds.length} part${p.seeds.length > 1 ? "s" : ""}` }),
                    ui.button("Cancel", () => this.cancelPicking()),
                    ui.button(`Split into ${Math.max(2, p.seeds.length)}`, () => this.confirmPicking(), { primary: true, lead: "scissors", disabled: p.seeds.length < 2 }));
            }
            return h("div", { class: "sq-edit-picking" },
                h("span", { class: "sq-note", text: `${p.ids.length} object${p.ids.length > 1 ? "s" : ""}: ${p.ids.join(", ")}` }),
                ui.button("Cancel", () => this.cancelPicking()),
                ui.button(`Merge ${p.ids.length}`, () => this.confirmPicking(), { primary: true, lead: "object-group", disabled: p.ids.length < 2 }));
        }

        /** "Undo all corrections" while the uncorrected files are kept; when they went, say so. */
        restoreLink(ui) {
            const kept = this.s.info?.original;
            if (!kept) return null;
            if (kept.gone) return h("span", { class: "sq-note", title: "Kept for a week after the first save", text: "Original mask deleted after a week" });
            return ui.action("Undo all corrections", () => this.openRestore(), { disabled: this.s.busy || Boolean(this.s.info?.saving) });
        }

        // -- Revert -----------------------------------------------------------------------------------

        /** The Revert row at the end of the Review page, or the note that it was reverted. */
        revertSection(ui) {
            const job = this.job();
            if (!job?.id || !["done", "failed", "cancelled", "interrupted"].includes(job.state)) return [];
            const info = this.s.info;
            if (info?.reverted || job.attached?.state === "reverted") {
                return [ui.rule(), ui.notice("", "Reverted: this run's files were deleted and the project no longer uses them.")];
            }
            return [ui.rule(), h("div", { class: "sq-meta-row sq-revert-row" },
                h("span", { class: "sq-note", text: job.kind === "measure" ? "Delete this run's table, and take it off the project." : "Delete this run's masks and table, and take them off the project." }),
                h("button", { type: "button", class: "sq-action sq-revert-action", onclick: () => this.openRevert() },
                    icon("rotate-left"), h("span", { text: "Revert" })))];
        }

        async openRevert() {
            const job = this.job();
            if (!job?.id) return;
            this.modalState = { kind: "revert", loading: true, plan: null, error: null, busy: false };
            this.showModal();
            try {
                this.modalState.plan = await this.send("GET", `api/jobs/${encodeURIComponent(job.id)}/revert`);
            } catch (error) {
                this.modalState.error = error.message;
            }
            this.modalState.loading = false;
            this.drawModal();
        }

        showModal() {
            if (!this.revertModal) {
                this.revertModal = h("div", { class: "sq-modal-backdrop", role: "presentation",
                    onclick: (e) => { if (e.target === this.revertModal && !this.modalState?.busy) this.closeModal(); } });
                this.onModalKey = (e) => { if (e.key === "Escape" && !this.modalState?.busy) { e.stopPropagation(); this.closeModal(); } };
                document.addEventListener("keydown", this.onModalKey, true);
                document.body.appendChild(this.revertModal);
            }
            this.drawModal();
        }

        closeModal() {
            if (!this.revertModal) return;
            document.removeEventListener("keydown", this.onModalKey, true);
            this.revertModal.remove();
            this.revertModal = null;
        }

        drawModal() {
            if (!this.revertModal) return;
            if (this.modalState?.kind === "restore") return this.drawRestore();
            return this.drawRevert();
        }

        drawRestore() {
            const m = this.modalState || {};
            const kept = this.s.info?.original || {};
            const files = Object.values(kept.files || {});
            const when = kept.at ? new Date(kept.at * 1000).toLocaleString() : "the first save";
            const body = [
                h("p", { class: "sq-mm-text", text: `These files go back to how they were at ${when}, before the first saved correction:` }),
                h("ul", { class: "sq-revert-list" }, files.map((f) => h("li", { class: "sq-revert-file" },
                    icon(/\.(h5ad|csv)$/.test(f.from) ? "table-cells" : "draw-polygon"),
                    h("span", { class: "sq-revert-path", text: f.from })))),
                h("p", { class: "sq-mm-text", text: `Every correction saved since then is undone${this.s.pending.length ? ", and the ones not saved are dropped" : ""}. The project keeps using the same files.` }),
            ];
            if (kept.appliedBefore) body.push(h("p", { class: "sq-mm-text", text: `${kept.appliedBefore} correction${kept.appliedBefore > 1 ? "s" : ""} saved before Plexora kept copies stay.` }));
            if (m.error) body.push(h("div", { class: "sq-notice is-error" }, icon("circle-exclamation"), h("span", { text: m.error })));
            this.revertModal.replaceChildren(h("div", { class: "sq-modal sq-revert", role: "dialog", "aria-modal": "true", "aria-label": "Undo all corrections" },
                h("header", { class: "sq-mm-head" },
                    h("div", {}, h("h2", { text: "Undo all corrections?" })),
                    h("button", { type: "button", class: "sq-icon-button", "aria-label": "Close", title: "Close (Esc)",
                        disabled: m.busy, onclick: () => this.closeModal() }, icon("xmark"))),
                h("div", { class: "sq-revert-body" }, body),
                h("footer", { class: "sq-revert-foot" },
                    P().button("Cancel", () => this.closeModal(), { disabled: m.busy }),
                    P().button(m.busy ? "Putting them back…" : "Undo all corrections", () => this.doRestore(),
                        { primary: true, lead: "rotate-left", disabled: m.busy }))));
        }

        drawRevert() {
            const r = this.modalState || {};
            const plan = r.plan;
            const body = [];
            if (r.loading) body.push(h("p", { class: "sq-note", text: "Reading the run's record…" }));
            if (r.error) body.push(h("div", { class: "sq-notice is-error" }, icon("circle-exclamation"), h("span", { text: r.error })));
            if (plan) {
                const pc = plan.projectChange || {};
                body.push(h("p", { class: "sq-mm-text", text: plan.delete.length
                    ? `These ${plan.delete.length} item${plan.delete.length > 1 ? "s" : ""} are deleted from disk. They cannot be brought back.`
                    : "None of this run's files are on disk any more." }));
                if (plan.delete.length) {
                    body.push(h("ul", { class: "sq-revert-list" }, plan.delete.map((item) => h("li", { class: "sq-revert-file" },
                        icon(item.folder ? "folder" : item.kind === "table" ? "table-cells" : "draw-polygon"),
                        h("span", { class: "sq-revert-path", text: item.path }),
                        h("span", { class: "sq-revert-kind", text: REVERT_KIND[item.kind] || item.kind })))));
                }
                if (plan.keep?.length) {
                    body.push(h("p", { class: "sq-mm-text", text: "Kept:" }));
                    body.push(h("ul", { class: "sq-revert-list" }, plan.keep.map((item) => h("li", { class: "sq-revert-file is-kept" },
                        icon("lock"), h("span", { class: "sq-revert-path", text: item.path }), h("span", { class: "sq-revert-kind", text: item.why })))));
                }
                const changes = [];
                if (pc.mask) changes.push(pc.restore?.mask ? `its mask goes back to ${pc.restore.mask}` : "it is left without a mask");
                if (pc.table) changes.push(pc.restore?.table ? `its cell table goes back to ${pc.restore.table}` : "it is left without a cell table");
                body.push(h("div", { class: "sq-mm-section" },
                    h("strong", { class: "sq-mm-step-title", text: `Project ${plan.project}` }),
                    h("p", { class: "sq-mm-text", text: changes.length ? `This run's mask and table are taken off it: ${changes.join("; ")}.`
                        : "The project no longer uses this run's files; its record is not changed." }),
                    plan.corrections ? h("p", { class: "sq-mm-text", text: `The ${plan.corrections} correction${plan.corrections > 1 ? "s" : ""} made on this run go with it.` }) : null));
            }
            this.revertModal.replaceChildren(h("div", { class: "sq-modal sq-revert", role: "dialog", "aria-modal": "true", "aria-label": "Revert this run" },
                h("header", { class: "sq-mm-head" },
                    h("div", {}, h("h2", { text: "Revert this run?" }),
                        h("p", { class: "sq-meta", text: plan ? `Run ${plan.jobId}` : "" })),
                    h("button", { type: "button", class: "sq-icon-button", "aria-label": "Close", title: "Close (Esc)",
                        disabled: r.busy, onclick: () => this.closeModal() }, icon("xmark"))),
                h("div", { class: "sq-revert-body" }, body),
                h("footer", { class: "sq-revert-foot" },
                    P().button("Cancel", () => this.closeModal(), { disabled: r.busy }),
                    P().button(r.busy ? "Deleting…" : "Delete and revert", () => this.doRevert(),
                        { primary: true, lead: "trash-can", disabled: !plan || r.busy || r.loading }))));
            this.revertModal.querySelector(".sq-revert .sq-button.is-primary")?.classList.add("is-danger");
        }

        async doRevert() {
            const r = this.modalState;
            const job = this.job();
            if (!r?.plan || r.busy || !job?.id) return;
            r.busy = true;
            r.error = null;
            this.drawModal();
            try {
                await this.send("POST", `api/jobs/${encodeURIComponent(job.id)}/revert`, { confirm: true });
                if (this.s.jobId === job.id) this.reset();
                this.disarm();
                this.closeModal();
                this.c.state.job = await this.send("GET", `api/jobs/${encodeURIComponent(job.id)}`);
                await this.load(true);
            } catch (error) {
                r.busy = false;
                r.error = error.message;
                this.drawModal();
            }
            this.c.render();
        }
    }

    // -- words -------------------------------------------------------------------------------------

    const KIND_ICON = { add: "draw-polygon", split: "scissors", delete: "trash-can", merge: "object-group" };
    const REVERT_KIND = { cells: "Cell mask", nuclei: "Nuclei mask", masks: "Mask store", store: "Working store",
        table: "Cell table", corrections: "Corrections and their store", original: "Mask from before the corrections" };
    const idsOf = (p) => (p.kind === "split" ? [p.id] : p.ids || []);

    function editText(p) {
        if (p.kind === "add") return `Add a ${NOUN[p.target]?.[0] || "cell"}`;
        if (p.kind === "split") return `Split ${p.id} in ${p.seeds.length}`;
        if (p.kind === "delete") return p.ids.length > 3 ? `Delete ${p.ids.length} cells` : `Delete ${p.ids.join(", ")}`;
        return `Merge ${p.ids.join(" + ")}`;
    }

    function editDetail(p) {
        if (p.kind === "add") return `${p.points.length} corners`;
        if (p.kind === "split") return "One part per point";
        if (p.kind === "delete") return "Cell and nucleus";
        return "Keeps the smallest id";
    }

    function sumCounts(list) {
        const out = {};
        for (const c of list) for (const [k, v] of Object.entries(c || {})) out[k] = (out[k] || 0) + (Number(v) || 0);
        return out;
    }

    /** "+3 cells, 1 split, 2 deleted, 1 merged". */
    function countText(c) {
        if (!c) return "";
        const parts = [];
        if (c.cells) parts.push(`+${c.cells} ${c.cells === 1 ? "cell" : "cells"}`);
        if (c.nuclei) parts.push(`+${c.nuclei} ${c.nuclei === 1 ? "nucleus" : "nuclei"}`);
        if (c.split) parts.push(`${c.split} split`);
        if (c.deleted) parts.push(`${c.deleted} deleted`);
        if (c.merged) parts.push(`${c.merged} merged`);
        if (c.reshaped) parts.push(`${c.reshaped} reshaped`);
        return parts.join(", ");
    }

    /** Markers the hover card lists, and with Shift held. */
    const TIP_MARKERS = 8;
    const TIP_MARKERS_ALL = 60;

    /** Where a cell sits among the image's cells for one marker (0 dimmest .. 1
     * brightest) -> "top 3%" or "bottom 8%". */
    function placeText(place) {
        if (place == null) return "";
        const pct = (share) => Math.min(50, Math.max(1, Math.ceil(share * 100)));
        return place >= 0.5 ? `top ${pct(1 - place)}%` : `bottom ${pct(place)}%`;
    }

    /** 1234 -> "1.23k", 0.4567 -> "0.457": a marker's mean at a glance. */
    function compact(v) {
        const n = Number(v);
        if (!Number.isFinite(n)) return "?";
        const a = Math.abs(n);
        if (a >= 1e6) return `${(n / 1e6).toPrecision(3)}M`;
        if (a >= 1e4) return `${(n / 1e3).toPrecision(3)}k`;
        if (a >= 100) return String(Math.round(n));
        return n.toPrecision(3);
    }

    // -- geometry ------------------------------------------------------------------------------------

    const round = ([x, y]) => [Math.round(x * 100) / 100, Math.round(y * 100) / 100];

    function inside(runs, [x, y]) {
        const px = Math.floor(x), py = Math.floor(y);
        return (runs || []).some(([ry, x0, x1]) => ry === py && px >= x0 && px < x1);
    }

    /** Row runs [y, x0, x1) -> Map y -> sorted, merged [x0, x1) intervals. */
    function rowsOf(runs) {
        const rows = new Map();
        for (const [y, x0, x1] of runs || []) {
            if (!rows.has(y)) rows.set(y, []);
            rows.get(y).push([x0, x1]);
        }
        for (const [y, list] of rows) {
            list.sort((a, b) => a[0] - b[0]);
            const merged = [];
            for (const [a, b] of list) {
                const last = merged[merged.length - 1];
                if (last && a <= last[1]) last[1] = Math.max(last[1], b);
                else merged.push([a, b]);
            }
            rows.set(y, merged);
        }
        return rows;
    }

    /** [a, b) minus a sorted interval list -> what is left, as intervals. */
    function subtract(a, b, list) {
        const out = [];
        let at = a;
        for (const [c, d] of list || []) {
            if (d <= at) continue;
            if (c >= b) break;
            if (c > at) out.push([at, Math.min(c, b)]);
            at = Math.max(at, d);
            if (at >= b) break;
        }
        if (at < b) out.push([at, b]);
        return out;
    }

    /** The boundary pixels of a shape (4-neighbour), as row runs. */
    function boundaryRuns(runs) {
        const rows = rowsOf(runs);
        const out = [];
        for (const [y, list] of rows) {
            for (const [a, b] of list) {
                const edges = [[a, a + 1], [b - 1, b], ...subtract(a, b, rows.get(y - 1)), ...subtract(a, b, rows.get(y + 1))];
                for (const [x0, x1] of edges) if (x1 > x0) out.push([y, x0, x1]);
            }
        }
        return out;
    }

    /** The colour the mask's outlines are drawn in (the cell layer's colour table). */
    const OUTLINE = [255, 255, 255];
    // Measured, not derived: one cell hidden from the mask and drawn here instead,
    // at three zooms (Orion C06, 2026-12-13): 0.6-0.7 gives the mask's light and
    // the least pixel difference; the label tile is smoothed as it is scaled up.
    const OUTLINE_ALPHA = 0.65;

    /** Row runs minus every shape in `others` -> row runs. */
    function minus(runs, others) {
        if (!others?.length) return runs || [];
        const cut = rowsOf(others.flat());
        const out = [];
        for (const [y, x0, x1] of runs || []) for (const [a, b] of subtract(x0, x1, cut.get(y))) out.push([y, a, b]);
        return out;
    }

    /**
     * A shape's boundary pixels as the mask's outline test finds them: [x, y,
     * flags], flags naming the sides (1 up, 2 down, 4 left, 8 right) and corners
     * (16 up-left, 32 up-right, 64 down-left, 128 down-right) whose neighbour is
     * outside it. Built once per shape; drawOutline draws it at any zoom.
     */
    function outlineCells(runs) {
        const rows = rowsOf(runs);
        const has = (y, x) => {
            const list = rows.get(y);
            if (!list) return false;
            for (const [a, b] of list) { if (x < a) return false; if (x < b) return true; }
            return false;
        };
        const out = [];
        for (const [y, list] of rows) {
            for (const [a, b] of list) {
                for (let x = a; x < b; x++) {
                    const f = (has(y - 1, x) ? 0 : 1) | (has(y + 1, x) ? 0 : 2) | (x > a ? 0 : 4) | (x < b - 1 ? 0 : 8)
                        | (has(y - 1, x - 1) ? 0 : 16) | (has(y - 1, x + 1) ? 0 : 32)
                        | (has(y + 1, x - 1) ? 0 : 64) | (has(y + 1, x + 1) ? 0 : 128);
                    if (f) out.push([x, y, f]);
                }
            }
        }
        return out;
    }

    /** Draw outlineCells with each edge `w` image pixels wide, inside its pixel. */
    function drawOutline(g, cells, w, style) {
        if (!cells?.length) return;
        // One path, filled once: where a side and a corner overlap, the pixel is
        // painted once, as the mask paints it, not twice (bright dots at joins).
        g.beginPath();
        if (w >= 1) for (const [x, y] of cells) g.rect(x, y, 1, 1);
        else {
            const v = 1 - w;
            for (const [x, y, f] of cells) {
                if (f & 1) g.rect(x, y, 1, w);
                if (f & 2) g.rect(x, y + v, 1, w);
                if (f & 4) g.rect(x, y, w, 1);
                if (f & 8) g.rect(x + v, y, w, 1);
                if (f & 16) g.rect(x, y, w, w);
                if (f & 32) g.rect(x + v, y, w, w);
                if (f & 64) g.rect(x, y + v, w, w);
                if (f & 128) g.rect(x + v, y + v, w, w);
            }
        }
        g.fillStyle = style;
        g.fill("nonzero");
    }

    /** The edges of a shape between its pixels and the outside, as line
     *  segments [x0, y0, x1, y1] on pixel corners: what a ring is stroked along. */
    function edgeSegments(runs) {
        const rows = rowsOf(runs);
        const out = [];
        for (const [y, list] of rows) {
            for (const [a, b] of list) {
                out.push([a, y, a, y + 1], [b, y, b, y + 1]);
                for (const [x0, x1] of subtract(a, b, rows.get(y - 1))) if (x1 > x0) out.push([x0, y, x1, y]);
                for (const [x0, x1] of subtract(a, b, rows.get(y + 1))) if (x1 > x0) out.push([x0, y + 1, x1, y + 1]);
            }
        }
        return out;
    }

    /** Whether object `runs` shares an edge (4-neighbour) with any of `others`. */
    function touches(runs, others) {
        const rows = new Map();
        for (const list of others) {
            for (const [y, x0, x1] of list || []) {
                if (!rows.has(y)) rows.set(y, []);
                rows.get(y).push([x0, x1]);
            }
        }
        const overlap = (y, a0, a1) => (rows.get(y) || []).some(([b0, b1]) => a0 < b1 && b0 < a1);
        return (runs || []).some(([y, x0, x1]) => overlap(y, x0 - 1, x1 + 1) || overlap(y - 1, x0, x1) || overlap(y + 1, x0, x1));
    }

    /**
     * The parts a split gives: each pixel of the object to the seed nearest to
     * it along a path inside the object (SCIMAP Pro's editMask rule), by a
     * breadth-first walk from all seeds at once over 8-neighbours. Returns one
     * runs list per seed, in the seeds' order.
     */
    function splitParts(runs, seeds) {
        if (!runs?.length || !seeds?.length) return [];
        let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
        for (const [y, x0, x1] of runs) {
            if (y < minY) minY = y;
            if (y > maxY) maxY = y;
            if (x0 < minX) minX = x0;
            if (x1 > maxX) maxX = x1;
        }
        const w = maxX - minX, hgt = maxY - minY + 1;
        const owner = new Int32Array(w * hgt).fill(-2);      // -2 outside, -1 inside unclaimed
        for (const [y, x0, x1] of runs) owner.fill(-1, (y - minY) * w + (x0 - minX), (y - minY) * w + (x1 - minX));
        let frontier = [];
        seeds.forEach(([sx, sy], k) => {
            const x = Math.floor(sx) - minX, y = Math.floor(sy) - minY;
            const i = y * w + x;
            if (x >= 0 && x < w && y >= 0 && y < hgt && owner[i] === -1) { owner[i] = k; frontier.push(i); }
        });
        while (frontier.length) {
            const next = [];
            for (const i of frontier) {
                const x = i % w, y = (i - x) / w;
                for (let dy = -1; dy <= 1; dy++) {
                    for (let dx = -1; dx <= 1; dx++) {
                        if (!dx && !dy) continue;
                        const nx = x + dx, ny = y + dy;
                        if (nx < 0 || ny < 0 || nx >= w || ny >= hgt) continue;
                        const j = ny * w + nx;
                        if (owner[j] === -1) { owner[j] = owner[i]; next.push(j); }
                    }
                }
            }
            frontier = next;
        }
        const parts = seeds.map(() => []);
        for (let y = 0; y < hgt; y++) {
            let start = 0, who = owner[y * w];
            for (let x = 1; x <= w; x++) {
                const now = x < w ? owner[y * w + x] : -3;
                if (now !== who) {
                    if (who >= 0) parts[who].push([y + minY, start + minX, x + minX]);
                    start = x;
                    who = now;
                }
            }
        }
        return parts;
    }

    function dedupe(points, tolerance) {
        const out = [];
        for (const p of points) {
            const last = out[out.length - 1];
            if (!last || Math.hypot(p[0] - last[0], p[1] - last[1]) > tolerance) out.push(p);
        }
        return out;
    }

    /** Ramer-Douglas-Peucker, iterative (QcFreehand.simplify). */
    function simplify(points, epsilon) {
        if (points.length < 4) return points.slice();
        const keep = new Uint8Array(points.length);
        keep[0] = keep[points.length - 1] = 1;
        const stack = [[0, points.length - 1]];
        while (stack.length) {
            const [first, last] = stack.pop();
            const [ax, ay] = points[first];
            const [bx, by] = points[last];
            const dx = bx - ax, dy = by - ay;
            const length = Math.hypot(dx, dy);
            let far = -1, farthest = epsilon;
            for (let i = first + 1; i < last; i++) {
                const [px, py] = points[i];
                const d = length < 1e-9 ? Math.hypot(px - ax, py - ay) : Math.abs(dy * px - dx * py + bx * ay - by * ax) / length;
                if (d > farthest) { farthest = d; far = i; }
            }
            if (far >= 0) { keep[far] = 1; stack.push([first, far], [far, last]); }
        }
        return points.filter((_, i) => keep[i]);
    }

    function area(points) {
        let sum = 0;
        for (let i = 0; i < points.length; i++) {
            const [x0, y0] = points[i];
            const [x1, y1] = points[(i + 1) % points.length];
            sum += x0 * y1 - x1 * y0;
        }
        return sum / 2;
    }

    SegquantEdit.countText = countText;
    SegquantEdit.sumCounts = sumCounts;
    SegquantEdit.touches = touches;
    SegquantEdit.splitParts = splitParts;
    SegquantEdit.boundaryRuns = boundaryRuns;
    SegquantEdit.edgeSegments = edgeSegments;
    SegquantEdit.outlineCells = outlineCells;
    SegquantEdit.minus = minus;
    // Fine-tune model (segquantTrain.js) draws and edits its boxes with the same hand.
    SegquantEdit.drawOutline = drawOutline;
    SegquantEdit.inside = inside;
    SegquantEdit.simplify = simplify;
    SegquantEdit.dedupe = dedupe;
    SegquantEdit.area = area;
    SegquantEdit.COLORS = COLORS;
    window.SegquantEdit = SegquantEdit;
})();

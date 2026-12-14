/* Segment & Quantify: Fine-tune model (server/training.py).
 *
 * Owner, 2026-12-13: a "Fine-tune model" button beside "Auto-optimize
 * settings" on the Preview page, then on the Review page, then in Manage
 * models; the person draws several boxes, with a quiet instruction to box
 * the difficult places. The rest is a proposal:
 *
 * The page turns into the training view. "Draw a box" arms the image: a drag
 * draws the box, the server segments it with the page's settings (with a
 * margin, so an object the box edge cuts is left out instead of taught cut),
 * and its objects are drawn: white for those inside, which are taught, dim
 * for those the edge cuts. Correcting a box uses the Review page's hand:
 * Delete (click), Merge (click two or more, then Merge), Split (click a seed
 * per part inside one object, then Split) and Draw (outline an object the
 * model missed). Each correction is applied at once by SCIMAP Pro's editMask
 * on the box's own store, so there is nothing to save.
 *
 * Train collects the boxes into a training set and fine-tunes the model
 * (sm.im.trainingSet, sm.im.fineTune) as one run with progress and Cancel.
 * With two or more boxes, one is set aside to check the model on (the last,
 * unless the person picks another); the result says whether it improved
 * there, and "Use this model" makes it the page's model.
 */
(function () {
    "use strict";

    const P = () => window.SegquantPages;
    const E = () => window.SegquantEdit;
    const h = (...args) => P().h(...args);
    const icon = (...args) => P().icon(...args);
    const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;

    const POLL_MS = 1500;
    const BOX = [255, 255, 255];
    const ACTIVE = [255, 140, 26];
    const CHECK = [167, 139, 250];
    const TOOLS = [
        ["delete", "trash-can", "Delete"],
        ["merge", "object-group", "Merge"],
        ["split", "scissors", "Split"],
        ["draw", "pen-nib", "Draw"],
    ];
    const HINTS = {
        delete: "Click an object that is not a cell.",
        merge: "Click the pieces of one cell, then Merge.",
        split: "Click once inside each cell that is stuck together, then Split.",
        draw: "Drag round a cell the model missed.",
    };

    class SegquantTrain {
        constructor(controller) {
            this.c = controller;
            this.ctx = controller.ctx;
            this.open = false;
            this.from = null;        // the step the person came from
            this.s = { info: null, error: null, busy: null, drawing: false, active: null, tool: "delete",
                picks: [], seeds: [], name: "", objects: new Map() };
            this.overlay = null;
            this.handlers = [];
            this.drag = null;        // box being drawn [x0, y0, x1, y1]
            this.stroke = null;      // outline being drawn
            this.timer = null;
        }

        // -- the server --------------------------------------------------------------

        async send(method, path, body) {
            const init = { method, headers: {} };
            let url = this.ctx.url(`plugins/segquant/api/${path}`);
            if (method === "GET") url += `${url.includes("?") ? "&" : "?"}datasource=${encodeURIComponent(this.ctx.datasource)}`;
            else {
                init.headers["Content-Type"] = "application/json";
                init.body = JSON.stringify({ datasource: this.ctx.datasource, ...(body || {}) });
            }
            const response = await fetch(url, init);
            let data = null;
            try { data = await response.json(); } catch (_) { data = null; }
            if (!response.ok) {
                const error = new Error(data?.error || `${response.status} ${response.statusText}`);
                error.status = response.status;
                error.data = data;
                error.kind = data?.kind;
                throw error;
            }
            return data;
        }

        async load() {
            try {
                this.s.info = await this.send("GET", "train?devices=1");
                this.s.error = null;
            } catch (error) {
                this.s.error = error.message;
            }
            this.watch();
            this.render();
        }

        /** Refresh while a training run goes. */
        watch() {
            clearTimeout(this.timer);
            const run = this.s.info?.run;
            if (!this.open || !run || ["done", "failed", "cancelled", "interrupted"].includes(run.state)) return;
            this.timer = setTimeout(() => this.load(), POLL_MS);
        }

        render() {
            this.c.render();
            this.overlay?.invalidate?.();
        }

        // -- open and close ------------------------------------------------------------------

        show() {
            if (this.open) return;
            this.open = true;
            this.from = this.c.state.step;
            this.c.state.folded = false;
            this.c.edit?.sync();          // the Review page's corrections step aside
            this.c.overlay?.invalidate?.();   // and the previews: the boxes are drawn instead
            if (!this.overlay) this.overlay = this.ctx.layers?.addOverlay?.({ id: "training", kind: "shapes", draw: (o) => this.draw(o) }) || null;
            this.overlay?.setVisible?.(true);
            this.listen();
            this.load().then(() => this.loadObjects());
        }

        close() {
            if (!this.open) return;
            this.open = false;
            clearTimeout(this.timer);
            this.unlisten();
            this.s.drawing = false;
            this.s.active = null;
            this.overlay?.setVisible?.(false);
            this.setCursor("");
            this.c.edit?.sync();
            this.c.overlay?.invalidate?.();
            this.c.render();
        }

        onHide() { if (this.open) { this.unlisten(); this.overlay?.setVisible?.(false); } }
        onShow() { if (this.open) { this.listen(); this.overlay?.setVisible?.(true); } }

        teardown() {
            clearTimeout(this.timer);
            this.unlisten();
            this.overlay?.remove?.();
            this.overlay = null;
        }

        // -- the boxes -------------------------------------------------------------------------

        boxes() {
            return (this.s.info?.boxes || []).filter((b) => b.project === this.ctx.datasource);
        }

        async loadObjects() {
            for (const box of this.boxes()) {
                if (this.s.objects.has(box.id)) continue;
                try {
                    this.s.objects.set(box.id, await this.send("GET", `train/box/${encodeURIComponent(box.id)}/objects`));
                } catch (_) { /* drawn as a frame only */ }
            }
            this.overlay?.invalidate?.();
        }

        armDrawing() {
            this.s.drawing = !this.s.drawing;
            this.s.active = null;
            this.applyCursor();
            this.render();
        }

        async addBox(box) {
            this.s.drawing = false;
            this.s.busy = "box";
            this.s.error = null;
            this.render();
            try {
                const before = new Set((this.s.info?.boxes || []).map((b) => b.id));
                this.s.info = await this.send("POST", "train/box", { ...this.c.settingsBody(), box });
                const made = this.s.info.boxes.find((b) => !before.has(b.id));
                if (made) {
                    this.s.objects.set(made.id, await this.send("GET", `train/box/${encodeURIComponent(made.id)}/objects`));
                    this.s.active = made.id;
                    this.s.picks = [];
                    this.s.seeds = [];
                }
            } catch (error) {
                if (this.c.licenceRefused?.(error)) return;
                this.s.error = error.message;
            } finally {
                this.s.busy = null;
                this.applyCursor();
                this.render();
            }
        }

        activate(id) {
            this.s.active = this.s.active === id ? null : id;
            this.s.drawing = false;
            this.s.picks = [];
            this.s.seeds = [];
            const box = this.boxes().find((b) => b.id === id);
            if (box && this.s.active) this.focus(box.box);
            this.applyCursor();
            this.render();
        }

        focus(region) {
            const [x0, y0, x1, y1] = region;
            const pad = Math.max(x1 - x0, y1 - y0) * 0.25;
            this.c.focusPreview({ key: this.c.state.focus, region: [x0 - pad, y0 - pad, x1 + pad, y1 + pad] });
        }

        async setCheck(box, on) {
            try {
                this.s.info = await this.send("POST", `train/box/${encodeURIComponent(box.id)}`, { heldOut: on });
            } catch (error) { this.s.error = error.message; }
            this.render();
        }

        async remove(box) {
            try {
                this.s.info = await this.send("DELETE", `train/box/${encodeURIComponent(box.id)}`, {});
                this.s.objects.delete(box.id);
                if (this.s.active === box.id) this.s.active = null;
            } catch (error) { this.s.error = error.message; }
            this.render();
        }

        async clearAll() {
            try {
                this.s.info = await this.send("POST", "train/clear", {});
                this.s.objects.clear();
                this.s.active = null;
            } catch (error) { this.s.error = error.message; }
            this.render();
        }

        // -- corrections -------------------------------------------------------------------------

        pickTool(tool) {
            this.s.tool = tool;
            this.s.picks = [];
            this.s.seeds = [];
            this.applyCursor();
            this.render();
        }

        objectAt(point) {
            const found = this.s.objects.get(this.s.active) || {};
            for (const target of ["cells", "nuclei"]) {
                for (const o of found[target] || []) {
                    if (E().inside(o.runs, point)) return { ...o, target };
                }
            }
            return null;
        }

        async correct(edits) {
            const id = this.s.active;
            if (!id || this.s.busy) return;
            this.s.busy = "edit";
            this.s.error = null;
            this.applyCursor();
            this.render();
            try {
                const out = await this.send("POST", `train/box/${encodeURIComponent(id)}/edit`, { edits });
                this.s.objects.set(id, out.objects);
                this.s.info = out.state;
            } catch (error) {
                this.s.error = error.message;
            } finally {
                this.s.busy = null;
                this.s.picks = [];
                this.s.seeds = [];
                this.applyCursor();
                this.render();
            }
        }

        clickAt(point) {
            const tool = this.s.tool;
            const hit = this.objectAt(point);
            if (tool === "delete") {
                if (hit) this.correct([{ kind: "delete", ids: [hit.id] }]);
                return;
            }
            if (tool === "merge") {
                if (!hit) return;
                const at = this.s.picks.indexOf(hit.id);
                if (at >= 0) this.s.picks.splice(at, 1); else this.s.picks.push(hit.id);
            } else if (tool === "split") {
                if (!hit) return;
                if (this.s.picks.length && this.s.picks[0] !== hit.id) { this.s.picks = []; this.s.seeds = []; }
                this.s.picks = [hit.id];
                this.s.seeds.push(point);
            }
            this.render();
        }

        commit() {
            if (this.s.tool === "merge" && this.s.picks.length >= 2) this.correct([{ kind: "merge", ids: this.s.picks.slice() }]);
            else if (this.s.tool === "split" && this.s.seeds.length >= 2) this.correct([{ kind: "split", id: this.s.picks[0], seeds: this.s.seeds.slice() }]);
        }

        // -- training -------------------------------------------------------------------------------

        async train() {
            this.s.busy = "start";
            this.s.error = null;
            this.render();
            try {
                this.s.info = await this.send("POST", "train/start", { name: this.s.name.trim() || null });
                this.s.active = null;
                this.s.drawing = false;
            } catch (error) {
                if (this.c.licenceRefused?.(error)) return;
                this.s.error = error.message;
            } finally {
                this.s.busy = null;
                this.applyCursor();
                this.render();
                this.watch();
            }
        }

        async cancel() {
            try { this.s.info = await this.send("POST", "train/cancel", {}); } catch (error) { this.s.error = error.message; }
            this.render();
        }

        async useModel(id) {
            await this.c.loadModels?.(true);
            this.c.chooseModel(id);
            this.close();
        }

        // -- the pointer ------------------------------------------------------------------------------

        viewer() { return this.ctx.viewer?.viewer || null; }

        listen() {
            const viewer = this.viewer();
            if (!viewer || this.handlers.length) return;
            const on = (name, fn) => { viewer.addHandler(name, fn); this.handlers.push([name, fn]); };
            on("canvas-press", (e) => this.press(e));
            on("canvas-drag", (e) => this.dragging(e));
            on("canvas-drag-end", (e) => this.dragEnd(e));
            on("canvas-click", (e) => this.click(e));
            this.onKey = (e) => {
                if (window.PlexoraShortcuts?.isTyping?.()) return;
                if (e.key === "Escape") {
                    if (this.s.picks.length || this.s.seeds.length) { this.s.picks = []; this.s.seeds = []; }
                    else if (this.s.drawing) this.s.drawing = false;
                    else this.s.active = null;
                    this.applyCursor();
                    this.render();
                } else if (e.key === "Enter") this.commit();
            };
            document.addEventListener("keydown", this.onKey);
        }

        unlisten() {
            const viewer = this.viewer();
            for (const [name, fn] of this.handlers) viewer?.removeHandler(name, fn);
            this.handlers = [];
            if (this.onKey) document.removeEventListener("keydown", this.onKey);
        }

        setCursor(cursor) { const v = this.viewer(); if (v?.canvas) v.canvas.style.cursor = cursor; }

        applyCursor() {
            if (!this.open) return;
            this.setCursor(this.s.busy ? "progress" : this.s.drawing || (this.s.active && this.s.tool === "draw") ? "crosshair"
                : this.s.active ? "pointer" : "");
        }

        toImage(position) {
            const viewer = this.viewer();
            const item = viewer?.world?.getItemAt(0);
            if (!item) return null;
            if (item.source && typeof item.source.getImagePixel === "function") return item.source.getImagePixel(item, position);
            const vp = window.PlexoraViewTransform ? window.PlexoraViewTransform.pointFromPixel(viewer, position)
                : viewer.viewport.pointFromPixel(position);
            const p = item.viewportToImageCoordinates(vp);
            const scale = 2 ** (this.ctx.config?.extraZoomLevels || 0);
            return [p.x / scale, p.y / scale];
        }

        live() { return this.open && !this.s.busy && (this.s.drawing || this.s.active); }

        press(e) {
            this.drag = null;
            this.stroke = null;
            if (!this.live()) return;
            const point = this.toImage(e.position);
            if (!point) return;
            if (this.s.drawing) this.drag = [point[0], point[1], point[0], point[1]];
            else if (this.s.tool === "draw") this.stroke = [point];
        }

        dragging(e) {
            if (!this.drag && !this.stroke) return;
            e.preventDefaultAction = true;
            const point = this.toImage(e.position);
            if (!point) return;
            if (this.drag) { this.drag[2] = point[0]; this.drag[3] = point[1]; }
            else this.stroke.push(point);
            this.overlay?.invalidate?.();
        }

        dragEnd(e) {
            if (this.drag) {
                e.preventDefaultAction = true;
                const [ax, ay, bx, by] = this.drag;
                this.drag = null;
                const box = [Math.min(ax, bx), Math.min(ay, by), Math.max(ax, bx), Math.max(ay, by)].map(Math.round);
                const least = this.s.info?.box?.min || 48;
                if (box[2] - box[0] < least || box[3] - box[1] < least) {
                    this.s.error = `Drag a larger box: at least ${least} pixels on a side.`;
                    this.render();
                    return;
                }
                this.addBox(box);
                return;
            }
            if (this.stroke) {
                e.preventDefaultAction = true;
                const ed = E();
                const points = ed.simplify(ed.dedupe(this.stroke, 0.75), 1.5);
                this.stroke = null;
                this.overlay?.invalidate?.();
                if (points.length >= 3 && Math.abs(ed.area(points)) >= 16) {
                    const targets = this.boxes().find((b) => b.id === this.s.active)?.targets || ["cells"];
                    this.correct([{ kind: "add", target: targets[0], points }]);
                }
            }
        }

        click(e) {
            if (!this.live() || this.s.drawing || !e.quick) return;
            e.preventDefaultAction = true;
            if (this.s.tool === "draw") return;
            const point = this.toImage(e.position);
            if (point) this.clickAt(point);
        }

        // -- drawing ------------------------------------------------------------------------------------

        draw(opts) {
            const g = opts.context;
            if (!g || !this.open) return;
            const px = opts.px || 1;
            const ed = E();
            const frame = (r, color, dashed, width = 1.5) => {
                g.save();
                g.lineWidth = width * px;
                g.strokeStyle = rgba(color, 0.95);
                if (dashed) g.setLineDash([6 * px, 4 * px]);
                g.strokeRect(r[0], r[1], r[2] - r[0], r[3] - r[1]);
                g.restore();
            };
            const fill = (runs, color, alpha) => {
                g.fillStyle = rgba(color, alpha);
                for (const [y, x0, x1] of runs || []) g.fillRect(x0, y, x1 - x0, 1);
            };
            const w = Math.min(1, px);
            for (const box of this.boxes()) {
                const found = this.s.objects.get(box.id) || {};
                const active = box.id === this.s.active;
                for (const target of ["cells", "nuclei"]) {
                    for (const o of found[target] || []) {
                        const color = target === "nuclei" ? ed.COLORS.nuclei : [255, 255, 255];
                        ed.drawOutline(g, ed.outlineCells(o.runs), w, rgba(color, o.inside ? (active ? 0.9 : 0.6) : 0.22));
                        if (active && this.s.picks.includes(o.id)) fill(o.runs, this.s.tool === "split" ? ed.COLORS.split : ed.COLORS.merge, 0.35);
                    }
                }
                frame(box.box, active ? ACTIVE : box.checking ? CHECK : BOX, !active, active ? 2.5 : 1.5);
            }
            for (const [x, y] of this.s.seeds) {
                g.beginPath();
                g.arc(x, y, 4 * px, 0, Math.PI * 2);
                g.fillStyle = rgba(ed.COLORS.split, 1);
                g.fill();
            }
            if (this.drag) {
                const [ax, ay, bx, by] = this.drag;
                frame([Math.min(ax, bx), Math.min(ay, by), Math.max(ax, bx), Math.max(ay, by)], ACTIVE, true);
            }
            if (this.stroke?.length > 1) {
                g.save();
                g.beginPath();
                g.moveTo(this.stroke[0][0], this.stroke[0][1]);
                for (const [x, y] of this.stroke.slice(1)) g.lineTo(x, y);
                g.lineWidth = 1.5 * px;
                g.strokeStyle = rgba(ACTIVE, 0.95);
                g.setLineDash([5 * px, 4 * px]);
                g.stroke();
                g.restore();
            }
        }

        // -- the page -----------------------------------------------------------------------------------

        page() {
            const pages = P();
            const { button } = pages;
            const s = this.s;
            const info = s.info;
            const body = [];
            const model = this.c.model();
            const modelName = (model?.title || this.c.state.modelId || "the model").split(" (")[0];
            const run = info?.run;
            const running = run && !["done", "failed", "cancelled", "interrupted"].includes(run.state);
            const otherModel = info?.model && info.model !== this.c.state.modelId;

            body.push(h("p", { class: "sq-train-lead", text: "Box the hard places, such as crowded, dim or odd-shaped cells, "
                + "and fix every cell inside. That is where training helps." }));
            if (s.error) body.push(h("div", { class: "sq-notice is-error" }, icon("circle-exclamation"), h("span", { text: s.error })));
            if (otherModel && !running) {
                body.push(h("div", { class: "sq-notice is-warn" }, icon("triangle-exclamation"),
                    h("span", { text: `These boxes were made with ${info.model}. Choose it on the Model page to add more, or clear them to start over.` })));
            }

            // How much there is to learn from.
            const aim = info?.aim || { objects: [100, 200], boxes: [3, 5] };
            const all = info?.boxes || [];
            const objects = info?.objects || 0;
            const fraction = Math.min(1, objects / aim.objects[0]);
            body.push(h("div", { class: "sq-train-count" },
                h("div", { class: "sq-train-count-text" },
                    h("strong", { text: pages.fmtCount(objects) }),
                    h("span", { text: ` cells to learn from, in ${all.length} box${all.length === 1 ? "" : "es"}` })),
                h("div", { class: "sq-progress" }, h("div", { class: "sq-progress-bar", style: `width:${Math.round(fraction * 100)}%` })),
                h("span", { class: "sq-note", text: `Aim for ${aim.objects[0]}–${aim.objects[1]} cells over ${aim.boxes[0]}–${aim.boxes[1]} boxes, ideally on more than one image.` })));

            if (!running) {
                body.push(h("button", { type: "button", class: `sq-opt-go${s.drawing ? " is-armed" : ""}`, disabled: Boolean(s.busy) || otherModel,
                    onclick: () => this.armDrawing() },
                    icon(s.busy === "box" ? "spinner" : "crop-simple", s.busy === "box" ? "fa-spin" : ""),
                    h("span", { text: s.busy === "box" ? "Segmenting the box…" : s.drawing ? "Drag a box on the image…" : "Draw a box" })));
            }

            // The boxes.
            const here = this.boxes();
            const elsewhere = all.length - here.length;
            if (all.length) {
                body.push(h("div", { class: "sq-cap" }, icon("crop-simple", "sq-cap-icon"), h("span", { class: "sq-cap-text", text: "Boxes" }),
                    running ? null : h("button", { type: "button", class: "sq-pill is-action", onclick: () => this.clearAll(), title: "Forget every box" }, "Clear")));
            }
            here.forEach((box, i) => {
                const active = box.id === s.active;
                const n = box.counts?.cells ?? box.counts?.nuclei ?? 0;
                body.push(h("div", { class: `sq-item sq-train-box${active ? " is-focus" : ""}${box.checking ? " is-check" : ""}` },
                    h("button", { type: "button", class: "sq-item-main", onclick: () => this.activate(box.id), disabled: running },
                        h("span", { class: "sq-item-icon" }, icon(active ? "pen-to-square" : "crop-simple")),
                        h("span", { class: "sq-item-text" },
                            h("strong", { text: `Box ${i + 1}${box.checking ? " · checks the model" : ""}` }),
                            h("span", { text: [`${pages.fmtCount(n)} whole cells`, box.edits ? `${box.edits} fix${box.edits === 1 ? "" : "es"}` : "not corrected yet",
                                `${box.box[2] - box.box[0]} × ${box.box[3] - box.box[1]} px`].join(" · ") }))),
                    h("button", { type: "button", class: `sq-icon-button${box.checking ? " is-on" : ""}`, disabled: running,
                        title: box.checking ? (box.auto ? "Set aside to check the model (the last box, chosen for you). Click to choose this one yourself." : "Set aside to check the model: not trained on")
                            : "Set this box aside to check the model on", "aria-pressed": box.checking ? "true" : "false",
                        onclick: () => this.setCheck(box, !(box.checking && !box.auto)) }, icon("clipboard-check")),
                    h("button", { type: "button", class: "sq-icon-button", title: "Forget this box", "aria-label": "Forget this box", disabled: running,
                        onclick: () => this.remove(box) }, icon("xmark"))));
                if (active) body.push(this.toolsRow());
            });
            if (elsewhere > 0) body.push(h("p", { class: "sq-note", text: `${elsewhere} more box${elsewhere === 1 ? "" : "es"} on other images of ${info.scope.replace(/^the dataset /, "")}.` }));

            // Train.
            if (all.length) {
                body.push(h("div", { class: "sq-rule", role: "presentation" }));
                body.push(this.trainBlock(modelName, run, running));
            }

            const head = h("header", { class: "sq-page-head" },
                h("div", {},
                    h("div", { class: "sq-page-count" }, h("span", { text: `Fine-tune · ${info?.scope || "this image"}` })),
                    h("h2", { class: "sq-page-title", text: `Fine-tune ${modelName}` })),
                h("button", { type: "button", class: "sq-icon-button", title: "Fold the page", "aria-label": "Fold the page",
                    onclick: () => this.c.fold(true) }, icon("chevron-right")));
            const foot = h("footer", { class: "sq-page-foot" },
                button("Back", () => this.close(), { lead: "chevron-left" }));
            return h("div", { class: "sq-page-inner" }, head, h("div", { class: "sq-page-body" }, body), foot);
        }

        toolsRow() {
            const s = this.s;
            const waiting = (s.tool === "merge" && s.picks.length >= 2) || (s.tool === "split" && s.seeds.length >= 2);
            return h("div", { class: "sq-train-tools" },
                h("div", { class: "sq-train-toolbar", role: "toolbar", "aria-label": "Correct this box" },
                    TOOLS.map(([id, ic, label]) => h("button", { type: "button", class: `sq-train-tool${s.tool === id ? " is-on" : ""}`,
                        "aria-pressed": s.tool === id ? "true" : "false", title: HINTS[id], onclick: () => this.pickTool(id) },
                        icon(ic), h("span", { text: label })))),
                h("p", { class: "sq-note", text: s.busy === "edit" ? "Applying…" : HINTS[s.tool] }),
                waiting ? h("div", { class: "sq-opt-actions" },
                    h("button", { type: "button", class: "sq-pill is-action", onclick: () => { s.picks = []; s.seeds = []; this.render(); } }, "Cancel"),
                    h("button", { type: "button", class: "sq-button is-primary", onclick: () => this.commit() }, s.tool === "merge" ? "Merge" : "Split")) : null);
        }

        trainBlock(modelName, run, running) {
            const pages = P();
            const s = this.s;
            const info = s.info;
            const out = [h("div", { class: "sq-cap" }, icon("graduation-cap", "sq-cap-icon"), h("span", { class: "sq-cap-text", text: "Train" }))];
            if (running) {
                const p = run.progress || {};
                const fraction = p.total ? (p.count || 0) / p.total : null;
                out.push(h("div", { class: "sq-opt-card is-running" },
                    h("span", { class: "sq-opt-spin" }, icon("spinner", "fa-spin")),
                    h("span", { class: "sq-opt-title", text: run.cancelling ? "Stopping…"
                        : p.total ? `Training · step ${p.count || 0} of ${p.total}${p.loss != null ? ` · loss ${Number(p.loss).toFixed(3)}` : ""}`
                        : run.message || "Starting…" }),
                    run.cancelling ? null : h("button", { type: "button", class: "sq-pill is-action", onclick: () => this.cancel() }, "Cancel")));
                out.push(h("div", { class: "sq-progress" }, h("div", { class: `sq-progress-bar${fraction == null ? " is-indeterminate" : ""}`,
                    style: fraction == null ? "" : `width:${Math.round(fraction * 100)}%` })));
                out.push(h("p", { class: "sq-note", text: "You can leave this page; training goes on." }));
                return h("div", { class: "sq-opt" }, out);
            }
            if (run?.state === "done" && run.report) out.push(this.result(run.report));
            else if (run?.state === "failed") out.push(h("div", { class: "sq-notice is-error" }, icon("circle-exclamation"), h("span", { text: `Training failed: ${run.error || ""}` })));
            else if (run?.state === "cancelled") out.push(h("p", { class: "sq-note", text: "The last training run was cancelled." }));
            // A box that checks the model scores against its corrections; uncorrected, it only
            // measures how far the new model moved from the original.
            const unchecked = (info?.boxes || []).filter((b) => b.checking && !b.edits);
            if (unchecked.length) {
                out.push(h("p", { class: "sq-note", text: `The box set aside to check the model is not corrected yet, so its score `
                    + "would only say how far the new model moved from the original. Correct it first." }));
            }
            const est = info?.estimate || {};
            const when = est.minutes ? `About ${est.minutes < 10 ? est.minutes : Math.round(est.minutes)} min${est.gpu === false ? " on a GPU; several times longer on this computer's CPU" : ""}.` : "";
            out.push(h("label", { class: "sq-train-name" },
                h("span", { text: "New model's name" }),
                h("input", { type: "text", class: "sq-inline-input sq-train-input", spellcheck: "false", placeholder: `${info?.model || "model"}-ft-…`, value: s.name, maxlength: "64",
                    oninput: (e) => { s.name = e.target.value; } })));
            out.push(h("button", { type: "button", class: "sq-opt-go is-primary", disabled: Boolean(s.busy) || !info?.objects,
                onclick: () => this.train() }, icon(s.busy === "start" ? "spinner" : "graduation-cap", s.busy === "start" ? "fa-spin" : ""),
                h("span", { text: `Train from ${pages.fmtCount(info?.objects || 0)} cells` })));
            out.push(h("p", { class: "sq-note", text: [when, `Starts from ${modelName}'s own weights; the original stays as it is.`].filter(Boolean).join(" ") }));
            return h("div", { class: "sq-opt" }, out);
        }

        result(report) {
            const pct = (v) => (v == null ? "–" : Number(v).toFixed(2));
            const lines = [];
            for (const target of Object.keys(report.after || {})) {
                const b = report.before?.[target] || {};
                const a = report.after[target] || {};
                lines.push(h("p", { class: "sq-opt-line" }, icon(target === "nuclei" ? "circle-dot" : "draw-polygon", "sq-opt-icon"),
                    h("span", { text: `${target === "nuclei" ? "Nuclei" : "Cells"}: F1 ${pct(b.f1)} → ${pct(a.f1)} · missed ${b.missed ?? "–"} → ${a.missed ?? "–"} · extra ${b.extra ?? "–"} → ${a.extra ?? "–"}` })));
            }
            const verdict = report.improved === true ? "Better on the box set aside"
                : report.improved === false ? "Not better on the box set aside: keep the original" : "Trained; no box was set aside to check it";
            return h("div", { class: "sq-opt-card" },
                h("span", { class: "sq-opt-title", text: `${report.model} · ${verdict}` }),
                ...lines,
                h("p", { class: "sq-opt-line is-quiet" }, icon("circle-info", "sq-opt-icon"),
                    h("span", { text: "The score is agreement with your corrections in that box, not accuracy in general." })),
                h("div", { class: "sq-opt-actions" },
                    h("button", { type: "button", class: "sq-button is-primary", onclick: () => this.useModel(report.model) }, "Use this model")));
        }
    }

    window.SegquantTrain = SegquantTrain;
})();

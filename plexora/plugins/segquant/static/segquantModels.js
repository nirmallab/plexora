/* Segment & Quantify: the Manage models window.
 *
 * A large window (owner, 2026-12-12) with three tabs -- Installed, Get more,
 * Your own -- laid out as Plexora's Settings page is: a rail on the left
 * listing the tab's models, and the chosen model on the right in captioned
 * sections. What a model takes and finds, its settings (installed models: the
 * same fields as the Model page, kept per model), and, for one SCIMAP Pro does
 * not distribute (Cellpose, StarDist, Mesmer, CellSAM), how to install it.
 * Owner, 2026-12-13: one click (packs.py) after "I have a licence to use these
 * weights", with the licence small above it (code, weights, training data,
 * and whether commercial use is restricted, from SCIMAP Pro's review); CellSAM
 * also asks for a DeepCell token, used once. Mesmer, and "Add them by hand",
 * keep the three steps: pip line, the person's own weights, the same tick.
 * A model of your own is a folder with an rdf.yaml (its settings under
 * config.scimappro) or a weights file.
 */
(function () {
    "use strict";

    // Looked up when called: the plugin's scripts arrive in no fixed order.
    const P = () => window.SegquantPages;
    const h = (...args) => P().h(...args);
    const icon = (...args) => P().icon(...args);

    // "cellpose>=4" -> pip install "cellpose>=4"; a sentence in brackets stays a note.
    function installLine(pkg) {
        const text = String(pkg || "").trim();
        const note = (text.match(/\(([^)]*)\)/) || [])[1] || "";
        const names = text.replace(/\([^)]*\)/g, "").trim();
        if (!names) return { line: "", note };
        return { line: "pip install " + names.split(/\s+/).map((n) => (/[<>=!~]/.test(n) ? `"${n}"` : n)).join(" "), note };
    }
    //: Families SCIMAP Pro's fineTune trains (sm.im.fineTune; generic ONNX/TorchScript are refused).
    const TRAINABLE = new Set(["instanseg", "cellpose", "stardist", "mesmer", "cellsam"]);
    /** A model fine-tuned here: it names its parent (rdf.yaml's training record). */
    const fineTuned = (m) => Boolean(m.parent || m.training || m.config?.scimappro?.training || /-ft-\d{8}/.test(m.id || ""));
    const firstUrl = (text) => (String(text || "").match(/https?:\/\/[^\s)]+/) || [])[0] || null;
    const cap = (text) => (text ? text[0].toUpperCase() + text.slice(1) : text);

    const targetsText = (m) => cap((m.targets || []).join(" and ")) || "–";
    const summary = (m) => [targetsText(m), (m.modalities || []).join(", ")].filter(Boolean).join(" · ");

    function inputsText(m) {
        const ch = m.channels || {};
        if (Array.isArray(ch.roles) && ch.roles.length) return ch.roles.map(cap).join(" + ");
        if (ch.roles === "rgb") return "An RGB image";
        const { min = 1, max = null } = ch;
        const count = max === null || max === undefined ? `${min} or more` : (min === max ? `${min}` : `${min} to ${max}`);
        return `${count} channel${max === 1 ? "" : "s"}, any marker`;
    }

    class SegquantModels {
        constructor(controller) {
            this.c = controller;
            this.tab = "installed";
            this.selected = {};      // tab -> model id (or "add" on Your own)
            this.busy = null;
            this.message = null;
            this.ticked = {};
            this.ownPath = "";
            this.weights = {};
            this.tokens = {};        // model id -> a DeepCell token typed here; sent once, never kept
            this.byHand = {};        // model id -> the manual steps are open
            this.getting = null;     // the one-click install's progress (packs.py)
            this.root = null;
        }

        models() { return this.c.state.models || []; }
        listFor(tab) {
            const all = this.models();
            if (tab === "installed") return all.filter((m) => m.installed);
            if (tab === "get") return all.filter((m) => !m.installed);
            // A listed model run from registered weights (it keeps its package) is not "your own";
            // one fine-tuned here is, whatever package runs it.
            return all.filter((m) => m.origin && m.origin !== "registry" && (!m.source?.package || fineTuned(m)));
        }

        /** `open()` the installed list, `open(id)` that model, `open(null, "get")` a tab. */
        open(modelId = null, tab = null) {
            const target = modelId && this.models().find((m) => m.id === modelId);
            if (tab) {
                this.tab = tab;
            } else if (target) {
                this.tab = target.installed ? "installed" : "get";
                this.selected[this.tab] = target.id;
            } else if (!this.root) {
                this.tab = "installed";
                this.selected.installed = this.c.state.modelId;
            }
            this.message = null;
            if (!this.getting) {
                this.c.api.getModelState().then(async (r) => {
                    this.getting = r.getting;
                    // Finished while this window was closed: the list does not know yet.
                    const g = this.getting;
                    if (g?.state === "done" && !this.models().find((m) => m.id === g.model)?.installed) await this.c.loadModels(true);
                    this.draw(); this.watchGet();
                }).catch(() => {});
            }
            if (!this.root) {
                this.root = h("div", { class: "sq-modal-backdrop", role: "presentation",
                    onclick: (e) => { if (e.target === this.root) this.close(); } });
                this.onKey = (e) => { if (e.key === "Escape") this.close(); };
                document.addEventListener("keydown", this.onKey);
                document.body.appendChild(this.root);
            }
            this.draw();
        }

        close() {
            clearTimeout(this.getTimer);
            if (!this.root) return;
            document.removeEventListener("keydown", this.onKey);
            this.root.remove();
            this.root = null;
        }

        current() {
            const list = this.listFor(this.tab);
            const want = this.selected[this.tab];
            if (this.tab === "own" && (want === "add" || !list.length)) return "add";
            return list.find((m) => m.id === want) || list[0] || null;
        }

        draw() {
            if (!this.root) return;
            const tabs = [["installed", "Installed"], ["get", "Get more"], ["own", "Your own"]];
            const chosen = this.current();
            const scroll = this.root.querySelector(".sq-mm-panel")?.scrollTop || 0;
            this.root.replaceChildren(h("div", { class: "sq-modal sq-mm", role: "dialog", "aria-modal": "true", "aria-label": "Models" },
                h("header", { class: "sq-mm-head" },
                    h("div", {},
                        h("h2", { text: "Models" }),
                        h("p", { class: "sq-meta", text: `Run in ${this.c.state.status?.python || "the segmentation Python"}` })),
                    h("button", { type: "button", class: "sq-icon-button", "aria-label": "Close", title: "Close (Esc)", onclick: () => this.close() }, icon("xmark"))),
                h("div", { class: "sq-mm-body" },
                    h("nav", { class: "sq-mm-rail", "aria-label": "Models" },
                        h("div", { class: "cell-mode-options sq-mm-tabs", role: "tablist" }, tabs.map(([id, text]) => h("button", {
                            type: "button", role: "tab", class: `cell-mode-option${id === this.tab ? " is-active" : ""}`, "aria-selected": String(id === this.tab),
                            onclick: () => { this.tab = id; this.message = null; this.draw(); } }, text))),
                        this.rail(chosen),
                        h("button", { type: "button", class: "sq-action sq-mm-check", onclick: () => this.refresh() }, icon("rotate-right"), " Check again")),
                    h("section", { class: "sq-mm-panel" },
                        this.message ? h("div", { class: `sq-notice ${this.message.error ? "is-error" : "is-ok"}`, text: this.message.text }) : null,
                        chosen === "add" ? this.addOwn() : chosen ? this.detail(chosen) : this.empty()))));
            const panel = this.root.querySelector(".sq-mm-panel");
            if (panel) panel.scrollTop = scroll;
        }

        rail(chosen) {
            const list = this.listFor(this.tab);
            const item = (key, title, blurb, extra) => h("button", {
                type: "button", class: `sq-mm-item${(chosen === key || chosen?.id === key) ? " is-active" : ""}`,
                onclick: () => { this.selected[this.tab] = key; this.message = null; this.draw(); } },
                h("span", { class: "sq-mm-item-text" },
                    h("span", { class: "sq-mm-item-name", text: title }),
                    h("span", { class: "sq-mm-item-blurb", text: blurb })),
                extra || null);
            const items = list.map((m) => item(m.id, m.title || m.id, summary(m),
                m.id === this.c.state.modelId ? h("span", { class: "sq-mm-dot", title: "In use", "aria-label": "In use" }) : null));
            if (this.tab === "own") items.unshift(item("add", "Add a model", "A bioimage.io folder or a weights file", null));
            return h("div", { class: "sq-mm-list" }, items.length ? items
                : h("p", { class: "sq-empty", text: this.tab === "installed" ? "No model is installed yet." : "Every model SCIMAP Pro knows is installed." }));
        }

        empty() {
            return h("p", { class: "sq-empty", text: this.tab === "installed" ? "Install one from Get more." : "Nothing to show." });
        }

        // -- one model ------------------------------------------------------------

        detail(m) {
            const st = this.c.state;
            const inUse = m.id === st.modelId;
            const out = [
                h("div", { class: "sq-mm-title" },
                    h("div", {},
                        h("h3", { text: m.title || m.id }),
                        h("p", { class: "sq-mm-lead", text: [summary(m), m.version ? `version ${m.version}` : null].filter(Boolean).join(" · ") })),
                    this.primary(m, inUse)),
            ];
            if (m.error) out.push(h("div", { class: "sq-notice is-error", text: m.error }));
            if (!m.installed && m.distribution !== "auto") {
                if (m.get?.oneClick) {
                    out.push(this.oneClick(m));
                    if (this.byHand[m.id]) out.push(this.install(m));
                } else {
                    if (m.get?.manual) out.push(h("p", { class: "sq-note sq-mm-why", text: m.get.manual }));
                    out.push(this.install(m));
                }
            }

            out.push(this.section("Inputs", null, h("dl", { class: "sq-facts" },
                h("dt", { text: "Takes" }), h("dd", { text: inputsText(m) }),
                h("dt", { text: "Finds" }), h("dd", { text: targetsText(m) }),
                h("dt", { text: "Trained at" }), h("dd", { text: m.pixelSize ? `${m.pixelSize} µm per pixel` : "Any pixel size" }),
                (m.devices || []).length ? [h("dt", { text: "Runs on" }), h("dd", { text: m.devices.map((d) => ({ cuda: "NVIDIA GPU", mps: "Apple GPU", cpu: "CPU" })[d] || d).join(", ") })] : null)));

            if (m.installed && (m.params || []).length) out.push(this.settings(m, inUse));
            // Owner, 2026-12-13: Fine-tune model here too (segquantTrain.js).
            if (m.installed && TRAINABLE.has(m.family) && !m.error) {
                out.push(this.section("Fine-tune", null,
                    h("p", { class: "sq-mm-text", text: fineTuned(m)
                        ? `Fine-tuned from ${m.parent || "another model"}. Training again starts from that model's own weights, with every box you keep.`
                        : "Box a few hard places on your images, correct every cell in them, and train a copy of this model on your corrections. This model stays as it is." }),
                    h("button", { type: "button", class: "sq-button", onclick: () => {
                        if (!inUse) this.c.chooseModel(m.id);
                        this.close();
                        this.c.train.show();
                    } }, icon("graduation-cap"), h("span", { text: "Fine-tune model" }))));
            }

            const link = firstUrl(m.source?.weightsUrl) || firstUrl(m.licence?.weights?.evidence) || null;
            if (m.citation || link) {
                out.push(this.section("Reference", null,
                    m.citation ? h("p", { class: "sq-mm-text", text: m.citation }) : null,
                    link ? h("a", { class: "sq-action", href: link, target: "_blank", rel: "noopener" }, "Source ", icon("arrow-up-right-from-square")) : null));
            }
            if (m.origin && m.origin !== "registry") {
                out.push(h("div", { class: "sq-mm-danger" },
                    h("button", { type: "button", class: "sq-action", disabled: Boolean(this.busy), onclick: () => this.act("remove", { model: m.id }) }, "Remove this model")));
            }
            return out;
        }

        primary(m, inUse) {
            if (m.installed) {
                return inUse ? h("span", { class: "sq-mm-status", text: "In use" })
                    : h("button", { type: "button", class: "sq-button is-primary", onclick: () => { this.c.chooseModel(m.id); this.close(); } }, "Use this model");
            }
            if (m.distribution === "auto") {
                return h("button", { type: "button", class: "sq-button is-primary", disabled: Boolean(this.busy), onclick: () => this.act("install", { model: m.id }) },
                    this.busy === m.id ? [icon("spinner", "fa-spin"), " Downloading"] : "Download");
            }
            return h("span", { class: "sq-mm-status", text: "Not installed" });
        }

        section(title, right, ...children) {
            return h("div", { class: "sq-mm-section" },
                h("div", { class: "sq-caption" }, h("span", { class: "control-label", text: title }), right || null),
                ...children);
        }

        /** "Code BSD-3-Clause · Weights BSD-3-Clause · Training data CC-BY-NC-4.0", from SCIMAP Pro's review. */
        licenceLine(m) {
            const l = m.licence || {};
            const name = (part) => {
                const spdx = l[part]?.spdx;
                if (!spdx || spdx === "unknown") return "not stated";
                if (spdx === "unclear") return "unclear";
                return spdx.startsWith("LicenseRef-") ? "own terms" : spdx;
            };
            const parts = [["Code", "code"], ["Weights", "weights"], ["Training data", "trainingData"]]
                .filter(([, key]) => l[key]).map(([label, key]) => `${label} ${name(key)}`);
            const link = firstUrl(l.weights?.evidence) || firstUrl(l.code?.evidence);
            return h("div", { class: "sq-mm-licence" },
                h("span", { text: parts.join(" · ") }),
                l.commercialUse === "restricted" ? h("span", { text: "Commercial use is restricted." }) : null,
                link ? h("a", { href: link, target: "_blank", rel: "noopener" }, "Licence ", icon("arrow-up-right-from-square")) : null);
        }

        /** One click: the licence small, the tick, a token where the source asks for one, Install. */
        oneClick(m) {
            const g = this.getting && this.getting.model === m.id ? this.getting : null;
            if (g && g.state === "running") return this.section("Install", null, this.progress(g));
            const id = `sq_have_${m.id}`;
            const token = m.get.token;
            const other = this.getting && this.getting.state === "running" ? this.getting : null;
            const ready = () => Boolean(this.ticked[m.id]) && (!token || Boolean((this.tokens[m.id] || "").trim())) && !other;
            const go = h("button", { type: "button", class: "sq-button is-primary", disabled: !ready(), onclick: () => this.get(m) },
                icon("download"), h("span", { text: "Install" }));
            const what = m.get.packInstalled ? "Downloads the weights" : `Installs ${m.get.packTitle} and downloads the weights`;
            return this.section("Install", null,
                g && g.state === "failed" ? h("div", { class: "sq-notice is-error", text: g.error || "The install stopped." }) : null,
                g && g.state === "cancelled" ? h("p", { class: "sq-note", text: "Cancelled. Nothing was added." }) : null,
                this.licenceLine(m),
                token ? h("div", { class: "sq-mm-token" },
                    h("input", { class: "plx-panel-field", type: "password", autocomplete: "off", spellcheck: "false",
                        placeholder: token.name, "aria-label": token.name, value: this.tokens[m.id] || "",
                        oninput: (e) => { this.tokens[m.id] = e.target.value; go.disabled = !ready(); } }),
                    h("p", { class: "sq-note" }, "Used once for this download, never saved. ",
                        h("a", { href: token.where, target: "_blank", rel: "noopener" }, "Get one ", icon("arrow-up-right-from-square")))) : null,
                h("label", { class: "sq-check", for: id },
                    h("input", { type: "checkbox", id, checked: Boolean(this.ticked[m.id]),
                        onchange: (e) => { this.ticked[m.id] = e.target.checked; go.disabled = !ready(); } }),
                    h("span", {}, "I have a licence to use these weights.")),
                h("div", { class: "sq-mm-go" }, go, h("span", { class: "sq-meta", text: other ? `${other.model} is installing` : what })),
                h("button", { type: "button", class: "sq-action sq-mm-byhand", onclick: () => { this.byHand[m.id] = !this.byHand[m.id]; this.draw(); } },
                    this.byHand[m.id] ? "Hide the manual steps" : "Have the weights already? Add them by hand"));
        }

        progress(g) {
            const glyph = { done: "circle-check", running: "spinner", failed: "circle-exclamation", cancelled: "circle-xmark", waiting: "circle" };
            return [
                h("div", { class: "sq-list sq-mm-stages" }, (g.stages || []).map((s) => h("div", { class: `sq-stage is-${s.state}` },
                    icon(glyph[s.state] || "circle", s.state === "running" ? "fa-spin" : ""), h("span", { text: s.label })))),
                h("div", { class: "sq-progress" }, h("div", { class: `sq-progress-bar${typeof g.fraction === "number" ? "" : " is-indeterminate"}`,
                    style: { width: typeof g.fraction === "number" ? `${Math.round(g.fraction * 100)}%` : "30%" } })),
                g.line ? h("p", { class: "sq-note sq-mm-line", text: g.line }) : null,
                h("div", { class: "sq-mm-go" }, h("button", { type: "button", class: "sq-button", onclick: () => this.cancelGet() }, icon("xmark"), h("span", { text: "Cancel" }))),
            ];
        }

        async get(m) {
            this.message = null;
            try {
                const reply = await this.c.api.getModel({ model: m.id, haveLicence: true, token: (this.tokens[m.id] || "").trim() || null });
                this.getting = reply.getting;
                delete this.tokens[m.id];
                this.watchGet();
            } catch (error) {
                if (error.status === 402) { this.close(); this.c.licenceRefused(error); return; }
                this.message = { error: true, text: error.message };
            }
            this.draw();
        }

        watchGet() {
            clearTimeout(this.getTimer);
            if (!this.getting || this.getting.state !== "running") return;
            this.getTimer = setTimeout(async () => {
                try {
                    this.getting = (await this.c.api.getModelState()).getting;
                } catch (_) { /* try again */ }
                if (this.getting && this.getting.state === "done") {
                    const id = this.getting.model;
                    await this.c.loadModels(true);
                    const m = this.models().find((x) => x.id === id);
                    this.tab = "installed";
                    this.selected.installed = id;
                    this.message = { text: `${m?.title || id} is installed.${this.getting.note ? " " + this.getting.note : ""}` };
                }
                this.draw();
                this.watchGet();
            }, 800);
        }

        async cancelGet() {
            try { this.getting = (await this.c.api.cancelGetModel()).getting; } catch (_) { /* shown on the next poll */ }
            this.draw();
            this.watchGet();
        }

        // A model SCIMAP Pro does not distribute, in three steps.
        install(m) {
            const how = installLine(m.source?.package);
            const link = firstUrl(m.source?.weightsUrl);
            const id = `sq_tick_${m.id}`;
            const path = this.weights[m.id] || "";
            const ready = () => Boolean(this.ticked[m.id]) && Boolean((this.weights[m.id] || "").trim()) && !this.busy;
            const add = h("button", { type: "button", class: "sq-button is-primary", disabled: !ready(), onclick: () => this.addWeights(m) },
                this.busy === m.id ? [icon("spinner", "fa-spin"), " Checking"] : "Add model");
            const step = (n, title, ...body) => h("li", { class: "sq-mm-step" },
                h("span", { class: "sq-mm-step-num", text: String(n) }),
                h("div", { class: "sq-mm-step-body" }, h("span", { class: "sq-mm-step-title", text: title }), ...body));
            return this.section(m.get?.oneClick ? "By hand" : "Install", null, m.get?.oneClick ? null : this.licenceLine(m), h("ol", { class: "sq-mm-steps" },
                step(1, "Install it in the segmentation Python",
                    how.line ? h("code", { class: "sq-code", text: how.line }) : null,
                    how.note ? h("p", { class: "sq-note", text: cap(how.note) + "." }) : null),
                step(2, "Point to its weights",
                    h("input", { class: "plx-panel-field", type: "text", placeholder: "/path/to/weights file or folder", value: path,
                        "aria-label": `${m.title || m.id} weights`, spellcheck: "false",
                        oninput: (e) => { this.weights[m.id] = e.target.value; add.disabled = !ready(); } }),
                    link ? h("a", { class: "sq-action", href: link, target: "_blank", rel: "noopener" }, "Where to get them ", icon("arrow-up-right-from-square")) : null),
                step(3, "Add it",
                    h("label", { class: "sq-check", for: id },
                        h("input", { type: "checkbox", id, checked: Boolean(this.ticked[m.id]),
                            onchange: (e) => { this.ticked[m.id] = e.target.checked; add.disabled = !ready(); } }),
                        h("span", {}, "I have a licence to use these weights.")),
                    h("div", {}, add))));
        }

        // The model's settings: the Model page's own fields, kept per model.
        settings(m, inUse) {
            const values = this.c.paramsOf(m.id);
            const changed = Object.keys(values).length;
            const rows = (m.params || []).filter((p) => p.group !== "advanced")
                .concat((m.params || []).filter((p) => p.group === "advanced"))
                .map((p) => P().paramField(p, values[p.name], (v) => { this.c.setParamOf(m.id, p.name, v); this.draw(); }, "sq_mm_param_"));
            return this.section("Settings",
                changed ? h("button", { type: "button", class: "sq-action", onclick: () => { this.c.resetParamsOf(m.id); this.draw(); } }, "Reset to defaults") : null,
                h("p", { class: "sq-note", text: inUse ? "The same settings as the Model page." : "Used when you choose this model." }),
                h("div", { class: "sq-params sq-mm-params" }, rows));
        }

        addOwn() {
            return [
                h("div", { class: "sq-mm-title" }, h("div", {},
                    h("h3", { text: "Add a model" }),
                    h("p", { class: "sq-mm-lead", text: "A folder with an rdf.yaml (bioimage.io), or a TorchScript or ONNX weights file. What it takes, what it finds and its settings come from the rdf.yaml's config.scimappro." }))),
                this.section("Location", null,
                    h("div", { class: "sq-own-row" },
                        h("input", { class: "plx-panel-field", type: "text", placeholder: "/path/to/model or weights file", value: this.ownPath, spellcheck: "false",
                            "aria-label": "Model folder or file", oninput: (e) => { this.ownPath = e.target.value; } }),
                        h("button", { type: "button", class: "sq-button is-primary", disabled: Boolean(this.busy),
                            onclick: () => this.ownPath.trim() && this.act("register", { path: this.ownPath.trim() }) }, "Add"))),
            ];
        }

        // -- actions --------------------------------------------------------------

        // SCIMAP Pro's order: the weights first, then the terms, then the
        // acknowledgement (the terms name the weights' checksum).
        async addWeights(m) {
            this.busy = m.id; this.message = null; this.draw();
            try {
                await this.c.api.modelAction("register", { model: m.id, path: (this.weights[m.id] || "").trim() });
                const terms = (await this.c.api.modelAction("terms", { model: m.id })).result || {};
                if (terms.needsAcknowledgement && !terms.acknowledged && terms.termsId) {
                    await this.c.api.modelAction("acknowledge", { model: m.id, termsId: terms.termsId });
                }
                delete this.weights[m.id];
                await this.c.loadModels(true);
                this.tab = "installed";
                this.selected.installed = m.id;
                this.message = { text: `${m.title || m.id} is installed.` };
            } catch (error) {
                if (error.status === 402) { this.close(); this.c.licenceRefused(error); return; }
                this.message = { error: true, text: error.message };
            } finally {
                this.busy = null; this.draw();
            }
        }

        async act(op, body) {
            this.busy = body.model || op; this.message = null; this.draw();
            try {
                const reply = await this.c.api.modelAction(op, body);
                await this.c.loadModels(true);
                if (op === "install") {
                    this.tab = "installed";
                    this.selected.installed = body.model;
                    this.message = { text: "Downloaded." };
                } else if (op === "register") {
                    this.ownPath = "";
                    this.selected.own = reply?.result?.model || null;
                    this.message = { text: "Added." };
                } else {
                    this.message = { text: "Removed." };
                }
            } catch (error) {
                if (error.status === 402) { this.close(); this.c.licenceRefused(error); return; }
                this.message = { error: true, text: error.message };
            } finally {
                this.busy = null; this.draw();
            }
        }

        async refresh() {
            this.message = null;
            await this.c.loadModels(true);
            this.draw();
        }
    }

    window.SegquantModels = SegquantModels;
})();

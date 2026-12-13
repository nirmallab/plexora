/* Segment & Quantify: the step pages that float on the right of the image.
 *
 * One page at a time, 320 px, little text (owner, 2026-12-12). Each page is
 * drawn from the controller's state by a plain function; nothing here keeps
 * state of its own, so redrawing is always safe.
 *
 *   Model    the model (a dropdown, "Manage models" beside it), its inputs,
 *            what to find, "Grow each nucleus" when that is Nuclei, and the
 *            model's own settings from SCIMAP Pro's parameter list.
 *   Preview  "Preview this view": outlines over the image, the numbers under
 *            them, out of date after any change.
 *   Run      what to measure, where the files go (beside the image, named
 *            after it), then the run itself.
 *   Review   what came out; the run is already in the project.
 */
(function () {
    "use strict";

    const STEPS = ["model", "preview", "run", "review"];
    const TITLES = { model: "Model", preview: "Preview", run: "Run", review: "Review" };

    function h(tag, attrs, ...children) {
        const el = document.createElement(tag);
        for (const [key, value] of Object.entries(attrs || {})) {
            if (value === null || value === undefined || value === false) continue;
            if (key === "class") el.className = value;
            else if (key === "text") el.textContent = value;
            else if (key.startsWith("on") && typeof value === "function") el.addEventListener(key.slice(2), value);
            else if (key === "style" && typeof value === "object") Object.assign(el.style, value);
            else if (value === true) el.setAttribute(key, "");
            else el.setAttribute(key, String(value));
        }
        for (const child of children.flat()) {
            if (child === null || child === undefined || child === false) continue;
            el.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
        }
        return el;
    }

    const icon = (name, extra = "") => h("span", { class: `fas fa-${name} ${extra}`.trim(), "aria-hidden": "true" });
    const label = (text, right) => h("div", { class: "sq-label-row" }, h("span", { class: "control-label", text }), right || null);

    function segmented(choices, value, onPick, { disabled = {} } = {}) {
        return h("div", { class: "cell-mode-options sq-seg", role: "radiogroup" },
            choices.map(([id, text]) => h("button", {
                type: "button", class: `cell-mode-option${id === value ? " is-active" : ""}`, role: "radio",
                "aria-checked": String(id === value), disabled: Boolean(disabled[id]),
                title: disabled[id] || null, onclick: () => onPick(id),
            }, text)));
    }

    function fmtSeconds(s) {
        if (s === null || s === undefined) return "";
        if (s < 60) return `${Math.max(1, Math.round(s))} s`;
        const m = Math.round(s / 60);
        return m < 60 ? `${m} min` : `${(s / 3600).toFixed(1)} h`;
    }

    const fmtCount = (n) => (n === null || n === undefined ? "–" : Number(n).toLocaleString());
    const shortPath = (p) => {
        if (!p) return "";
        const parts = String(p).split(/[\\/]/);
        return parts.length > 2 ? `…/${parts.slice(-2).join("/")}` : p;
    };

    // -- the model's settings, from SCIMAP Pro's Param list --------------------
    //
    // Plexora's own controls, never look-alikes: core's one slider
    // (PlexoraSlider: rail, fill and a typeable number), its number field
    // (.plx-number), a select that becomes Plexora's dropdown, and the
    // segmented control the cells bar uses. The label is the row's caption;
    // its help is the tooltip.

    const unitText = (unit) => (unit === "um" ? "µm" : unit || "");

    function numberControl({ id, value, min, max, step, unit, label, placeholder, onChange }) {
        const input = h("input", { class: "plx-number", type: "number", id, "aria-label": label,
            min: min ?? null, max: max ?? null, step: step ?? "any", value: value ?? "",
            placeholder: placeholder || null,
            onchange: (e) => onChange(e.target.value === "" ? null : Number(e.target.value)) });
        return h("div", { class: "plx-number-group sq-number" }, input,
            unit ? h("span", { class: "plx-number-unit", text: unit }) : null);
    }

    function paramField(param, value, onChange, idPrefix = "sq_param_") {
        const current = value === undefined ? param.default : value;
        const id = `${idPrefix}${param.name}`;
        const name = param.label || param.name;
        const unit = unitText(param.unit);
        let control;
        if (param.kind === "toggle" || param.type === "bool") {
            control = h("label", { class: "sq-toggle" },
                h("input", { type: "checkbox", id, checked: Boolean(current), onchange: (e) => onChange(e.target.checked) }),
                h("span", { class: "sq-toggle-track" }));
        } else if (param.kind === "segmented" && Array.isArray(param.choices)) {
            control = segmented(param.choices.map((v) => [v, String(v)]), current, onChange);
        } else if (Array.isArray(param.choices)) {
            control = h("select", { class: "plx-panel-field sq-param-select", id, "aria-label": name, onchange: (e) => onChange(e.target.value) },
                param.choices.map((v) => h("option", { value: v, selected: v === current }, String(v))));
        } else if (param.kind === "slider" && typeof window.PlexoraSlider === "function"
                   && Number.isFinite(Number(param.min)) && Number.isFinite(Number(param.max))) {
            control = h("div", { class: "sq-slider" });
            new window.PlexoraSlider(control, { min: Number(param.min), max: Number(param.max),
                step: param.step ?? "any", value: Number(current ?? param.min), unit,
                integer: param.type === "int", ariaLabel: name, onChange: (v) => onChange(Number(v)) });
        } else {
            control = numberControl({ id, value: current, min: param.min, max: param.max,
                step: param.step ?? (param.type === "int" ? 1 : "any"), unit, label: name,
                placeholder: current === null || current === undefined ? "Auto" : null, onChange });
        }
        const changed = value !== undefined && value !== param.default;
        return h("div", { class: `sq-param${changed ? " is-changed" : ""}` },
            h("label", { class: "sq-param-name", for: id, title: param.help || null }, name),
            control);
    }

    function shown(param, values) {
        if (!param.showIf) return true;
        return Object.entries(param.showIf).every(([key, want]) => {
            const have = values[key] === undefined ? undefined : values[key];
            return Array.isArray(want) ? want.includes(have) : have === want;
        });
    }

    // -- pages ---------------------------------------------------------------------

    function frame(c, step, body, foot) {
        const index = STEPS.indexOf(step);
        return h("div", { class: "sq-page-inner" },
            h("header", { class: "sq-page-head" },
                h("div", {},
                    h("div", { class: "sq-page-count", text: `${index + 1} of ${STEPS.length}` }),
                    h("h2", { class: "sq-page-title", text: TITLES[step] })),
                h("button", { type: "button", class: "sq-icon-button", title: "Fold the page", "aria-label": "Fold the page",
                    onclick: () => c.fold(true) }, icon("chevron-right"))),
            h("div", { class: "sq-page-body" }, body),
            foot ? h("footer", { class: "sq-page-foot" }, foot) : null);
    }

    // Owner, 2026-12-13: Segment & Quantify runs SCIMAP Pro only under a SCIMAP
    // Pro license. Asked first, before a large download it would be useless without.
    function needsLicence(st) {
        const lic = st.status?.licence;
        return Boolean(lic && lic.known && !lic.licensed);
    }

    function licenceGate(c) {
        const lic = c.state.status?.licence || {};
        const lede = lic.tier === "expired" ? "Your SCIMAP Pro license has ended."
            : lic.tier === "invalid" ? "The SCIMAP Pro license on this computer could not be verified."
                : "Segment & Quantify runs SCIMAP Pro, a separate product with its own license.";
        return [
            h("div", { class: "sq-caption" }, h("span", { class: "control-label", text: "SCIMAP Pro license" })),
            h("p", { class: "sq-note sq-lede", text: lede }),
            h("div", { class: "sq-gate-actions" },
                h("button", { type: "button", class: "sq-button is-primary", onclick: () => c.licenceDialog() }, "Add license"),
                h("button", { type: "button", class: "sq-button", onclick: () => c.startTrial() }, "Start a 30-day trial")),
            h("div", { class: "sq-meta-row" },
                lic.purchase_url ? h("a", { class: "sq-action", href: lic.purchase_url, target: "_blank", rel: "noopener" }, "Purchase license") : h("span"),
                action("Check again", () => c.checkSetup())),
            h("p", { class: "sq-note", text: "Already licensed in SCIMAP Pro on this computer? Plexora finds it on its own. The same license unlocks Analyze." }),
        ];
    }

    const STAGE_ICON = { done: "check", running: "spinner", failed: "xmark", cancelled: "xmark", waiting: "circle" };

    function setupView(c) {
        const st = c.state;
        const s = st.status || {};
        const job = s.setup;
        const body = [h("div", { class: "sq-caption" }, h("span", { class: "control-label", text: "Set up segmentation" }))];
        if (job && job.state === "running") {
            body.push(h("ol", { class: "sq-stages" }, job.stages.map((stage) => h("li", { class: `sq-stage is-${stage.state}` },
                icon(STAGE_ICON[stage.state] || "circle", stage.state === "running" ? "fa-spin" : ""),
                h("span", { text: stage.label })))));
            body.push(h("p", { class: "sq-note sq-setup-line", text: job.line || "Starting…" }));
            body.push(h("div", { class: "sq-meta-row" },
                h("span", { class: "sq-meta", text: `${fmtSeconds(job.seconds)} so far` }),
                action("Cancel", () => c.cancelSetup())));
            body.push(h("p", { class: "sq-note", text: "You can keep working in Plexora meanwhile." }));
            return body;
        }
        if (!s.canSetUp) {
            // A Python the person chose (Settings or PLEXORA_SEGMENT_PYTHON) that does not work.
            body.push(h("p", { class: "sq-note", text: s.error || "The Python chosen for segmentation cannot run it." }));
            body.push(h("p", { class: "sq-note", text: `It is ${s.python} (${s.origin === "settings" ? "Settings › Segment & Quantify" : s.origin}). Install SCIMAP Pro's segmentation there:` }));
            body.push(h("code", { class: "sq-code", text: s.install || 'pip install "scimappro[segment]"' }));
            body.push(h("p", { class: "sq-note", text: "Or clear that choice, and Plexora sets it up itself." }));
            return body;
        }
        if (job && job.state === "failed") {
            body.push(h("p", { class: "sq-note is-warn", text: `Setup stopped: ${job.error || "it failed"}` }));
            body.push(fold("What pip said", Boolean(st.setupLogOpen), () => { st.setupLogOpen = !st.setupLogOpen; c.render(); }));
            if (st.setupLogOpen) body.push(h("pre", { class: "sq-code sq-setup-log", text: (job.log || []).join("\n") }));
        } else {
            body.push(h("p", { class: "sq-note sq-lede", text: "Segmenting needs PyTorch and SCIMAP Pro's segmentation. Plexora installs them in a folder of its own, then downloads InstanSeg, the default model." }));
            body.push(h("p", { class: "sq-meta", text: "About 1 GB to download (more on Linux with a GPU) · a few minutes" }));
            if (job && job.state === "cancelled") body.push(h("p", { class: "sq-note", text: "Setup was cancelled; nothing was changed." }));
        }
        body.push(h("div", { class: "sq-gate-actions" },
            h("button", { type: "button", class: "sq-button is-primary", onclick: () => c.startSetup() },
                job && job.state === "failed" ? "Try again" : "Set up segmentation")));
        body.push(fold("Use your own Python", Boolean(st.ownPythonOpen), () => { st.ownPythonOpen = !st.ownPythonOpen; c.render(); }));
        if (st.ownPythonOpen) {
            body.push(h("p", { class: "sq-note", text: "For a GPU environment of your own: install SCIMAP Pro's segmentation there, then choose that Python in Settings › Segment & Quantify, or start Plexora with PLEXORA_SEGMENT_PYTHON." }));
            body.push(h("code", { class: "sq-code", text: s.install || 'pip install "scimappro[segment]"' }));
        }
        return body;
    }

    // A fold, as QC's sections fold: a chevron row, its count on the right.
    function fold(name, open, onToggle, meta) {
        return h("button", { type: "button", class: `sq-fold${open ? " is-open" : ""}`, "aria-expanded": String(open), onclick: onToggle },
            icon("chevron-right", "sq-fold-chev"), h("span", { class: "sq-fold-name", text: name }),
            meta ? h("span", { class: "sq-meta", text: meta }) : null);
    }
    const rule = () => h("div", { class: "sq-rule", role: "presentation" });
    const action = (text, onclick, extra = {}) => h("button", { type: "button", class: "sq-action", onclick, ...extra }, text);

    function modelPage(c) {
        const st = c.state;
        if (needsLicence(st)) return frame(c, "model", licenceGate(c));
        if (!st.status?.ready) return frame(c, "model", setupView(c));
        const model = c.model();
        const options = (st.models || []).slice().sort((a, b) => Number(Boolean(b.installed)) - Number(Boolean(a.installed)));
        const select = h("select", { class: "plx-panel-field sq-model-select", "aria-label": "Model",
            onchange: (e) => c.chooseModel(e.target.value) },
            options.map((m) => h("option", { value: m.id, selected: m.id === st.modelId },
                `${m.title || m.id}${m.installed ? "" : " · not installed"}`)));

        const missing = model && !model.installed;
        const body = [
            select,
            h("div", { class: "sq-meta-row" },
                missing ? h("span", { class: "sq-meta is-warn", text: "Not installed" }) : h("span"),
                missing ? action("Get it", () => c.openModels(model.id)) : action("Manage models", () => c.openModels())),
        ];
        if (model?.error) body.push(h("div", { class: "sq-notice is-error", text: model.error }));

        // Inputs
        body.push(rule());
        body.push(h("div", { class: "sq-caption" }, h("span", { class: "control-label", text: "Inputs" }),
            st.recommending ? h("span", { class: "sq-meta", text: "Choosing…" })
                : st.channelsEdited ? action("Reset", () => c.recommend(true), { title: "Back to the recommended channels" })
                    : h("span", { class: "sq-meta", text: "Recommended" })));
        body.push(inputs(c, model));

        // Find, and Grow each nucleus when Find is Nuclei
        const settings = model?.segmentSettings || [];
        const values = c.values();
        const find = [];
        for (const param of settings) {
            if (!shown(param, values)) continue;
            if (param.name === "target") {
                find.push(h("div", { class: "control-row sq-find" }, h("span", { class: "control-label", text: param.label || "Find" }),
                    segmented((param.choices || []).map((v) => [v, v[0].toUpperCase() + v.slice(1)]),
                        values.target, (v) => c.set({ target: v }))));
            } else if (param.name === "cellExpansion") {
                const px = !st.project?.pixelSize;
                find.push(h("div", { class: "sq-param" },
                    h("label", { class: "sq-param-name", for: "sq_grow", title: param.help || null }, "Grow each nucleus"),
                    numberControl({ id: "sq_grow", value: st.cellExpansion, min: 0, max: px ? 100 : param.max,
                        step: px ? 1 : (param.step ?? "any"), unit: px ? "px" : "µm", label: "Grow each nucleus",
                        placeholder: "0", onChange: (v) => c.set({ cellExpansion: v }) })));
            } else {
                find.push(paramField(param, st.params[param.name], (v) => c.setParam(param.name, v)));
            }
        }
        if (find.length) body.push(rule(), ...find);

        // The model's own settings, folded
        const params = (model?.params || []).filter((p) => shown(p, values));
        const basic = params.filter((p) => p.group !== "advanced");
        const advanced = params.filter((p) => p.group === "advanced");
        if (basic.length || advanced.length) {
            const changed = Object.keys(st.params).length;
            body.push(rule());
            body.push(fold("Settings", Boolean(st.settingsOpen), () => { st.settingsOpen = !st.settingsOpen; c.render(); },
                changed ? `${changed} changed` : null));
            if (st.settingsOpen) {
                const rows = basic.map((p) => paramField(p, st.params[p.name], (v) => c.setParam(p.name, v)));
                if (advanced.length) {
                    rows.push(fold("More", Boolean(st.moreOpen), () => { st.moreOpen = !st.moreOpen; c.render(); }));
                    if (st.moreOpen) rows.push(...advanced.map((p) => paramField(p, st.params[p.name], (v) => c.setParam(p.name, v))));
                }
                if (changed) rows.push(h("div", { class: "sq-meta-row" }, h("span"), action("Reset to defaults", () => c.resetParams())));
                body.push(h("div", { class: "sq-params" }, rows));
            }
        }

        const p = st.project || {};
        const pixel = p.pixelSize
            ? h("span", { class: "sq-meta", title: p.pixelSizeSource === "manual" ? "Pixel size, as set" : "Pixel size, from the file",
                text: `${Number(p.pixelSize).toPrecision(3)} µm/px` })
            : h("span", { class: "sq-meta", title: "No pixel size in the file: SCIMAP Pro estimates it from the nuclei, or sizes are in pixels.",
                text: "No pixel size" });
        const ready = model && model.installed;
        return frame(c, "model", body, [pixel,
            h("button", { type: "button", class: "sq-button is-primary", disabled: !ready, onclick: () => c.go("preview") },
                "Preview", icon("chevron-right"))]);
    }

    function inputs(c, model) {
        const st = c.state;
        const roles = model?.channels?.roles;
        const all = st.project?.channels || [];
        const row = (name, roleText, onRemove) => h("div", { class: "sq-chan" },
            h("span", { class: "sq-chan-name", text: name, title: name }),
            h("span", { class: "sq-chan-role", text: roleText || "" }),
            h("button", { type: "button", class: "sq-icon-button sq-chan-remove", title: `Remove ${name}`, "aria-label": `Remove ${name}`, onclick: onRemove }, icon("xmark")));
        const adder = (onAdd, taken, what = "Add channel") => h("select", { class: "sq-add", "aria-label": what,
            onchange: (e) => { if (e.target.value) onAdd(e.target.value); } },
            h("option", { value: "" }, what),
            all.filter((n) => !taken.includes(n)).map((n) => h("option", { value: n }, n)));
        const roleOf = (name) => st.roles?.[name] || "";
        const unnamed = st.project?.unnamed
            ? h("p", { class: "sq-note", text: `${st.project.unnamed} unnamed channel${st.project.unnamed > 1 ? "s" : ""}, called channel_1, channel_2 …` })
            : null;

        if (Array.isArray(roles) && roles.length) {
            const groups = c.groups();
            return h("div", { class: "sq-inputs" }, roles.map((role, i) => h("div", { class: "sq-input-group" },
                h("div", { class: "sq-role", text: role }),
                (groups[i] || []).map((n) => row(n, "", () => c.editGroup(i, groups[i].filter((x) => x !== n)))),
                adder((n) => c.editGroup(i, [...(groups[i] || []), n]), groups[i] || []))),
                roles.length > 1 ? h("p", { class: "sq-note", text: "Channels in one group are merged into one input." }) : null,
                unnamed);
        }
        const chosen = st.channels || [];
        const max = model?.channels?.max;
        return h("div", { class: "sq-inputs" },
            chosen.map((n) => row(n, roleOf(n), () => c.set({ channels: chosen.filter((x) => x !== n), channelsEdited: true }))),
            (!max || chosen.length < max) ? adder((n) => c.set({ channels: [...chosen, n], channelsEdited: true }), chosen) : null,
            unnamed);
    }

    function previewPage(c) {
        const st = c.state;
        const body = [];
        const current = c.previewKeySettings();
        body.push(h("button", { type: "button", class: "sq-button is-primary sq-wide", disabled: Boolean(st.previewing),
            onclick: () => c.previewView() },
            st.previewing ? [icon("spinner", "fa-spin"), " Segmenting this view…"] : [icon("expand"), " Preview this view"]));
        body.push(h("p", { class: "sq-note", text: "The part of the image you see, up to 2048 px a side. What you preview is exactly what the full run gives there." }));
        if (st.previewError) body.push(h("div", { class: "sq-notice is-error", text: st.previewError }));

        if (st.previews.length) {
            body.push(label("Show", null));
            body.push(segmented([["cells", "Cells"], ["nuclei", "Nuclei"], ["cells,nuclei", "Both"]], st.show, (v) => c.setShow(v)));
            body.push(label("Previews", h("button", { type: "button", class: "sq-link", onclick: () => c.clearPreviews() }, "Clear")));
            st.previews.slice().reverse().forEach((p, i) => {
                const stale = p.settingsJson !== current;
                const s = p.stats || {};
                const unit = p.pixelUnits ? "px²" : "µm²";
                const area = s.cells?.medianAreaUm2 ?? s.cells?.medianAreaPx ?? s.nuclei?.medianAreaUm2 ?? s.nuclei?.medianAreaPx;
                body.push(h("div", { class: `sq-patch${stale ? " is-stale" : ""}${p.key === st.focus ? " is-focus" : ""}` },
                    h("button", { type: "button", class: "sq-patch-main", onclick: () => c.focusPreview(p) },
                        h("span", { class: "sq-patch-title", text: `${st.previews.length - i}. ${p.region[2] - p.region[0]} × ${p.region[3] - p.region[1]} px` }),
                        h("span", { class: "sq-meta", text: [
                            s.cells ? `${fmtCount(s.cells.count)} cells` : null,
                            s.nuclei ? `${fmtCount(s.nuclei.count)} nuclei` : null,
                            area ? `median ${Math.round(area)} ${s.cells?.medianAreaUm2 || s.nuclei?.medianAreaUm2 ? unit : "px²"}` : null,
                            s.cellsWithoutNucleus ? `${fmtCount(s.cellsWithoutNucleus)} without a nucleus` : null,
                            `${fmtSeconds(p.seconds)}`,
                        ].filter(Boolean).join(" · ") })),
                    stale ? h("button", { type: "button", class: "sq-chip", title: "The settings changed since this preview", onclick: () => c.previewRegion(p.region) }, "Out of date · update") : null,
                    h("button", { type: "button", class: "sq-icon-button", title: "Remove", "aria-label": "Remove preview", onclick: () => c.removePreview(p.key) }, icon("xmark"))));
            });
        } else if (!st.previewing) {
            body.push(h("p", { class: "sq-empty", text: "Zoom to a typical area, then preview it. Try a crowded one too." }));
        }
        return frame(c, "preview", body, [
            h("button", { type: "button", class: "sq-button", onclick: () => c.go("model") }, icon("chevron-left"), " Model"),
            h("button", { type: "button", class: "sq-button is-primary", onclick: () => c.go("run") }, "Run ", icon("chevron-right")),
        ]);
    }

    const MEASURE = [
        ["shape", "Shape", "Perimeter, circularity, solidity"],
        ["compartments", "Nucleus, cytoplasm, membrane", "Each marker in each part of the cell; needs nuclei"],
        ["polarity", "Polarity", "How far each marker sits off the cell's centre"],
    ];

    function runPage(c) {
        const st = c.state;
        const job = st.job;
        if (job && !["done", "failed", "cancelled", "interrupted"].includes(job.state)) return runningPage(c, job);
        const body = [];
        const out = st.outputs;
        const values = c.values();
        const hasNuclei = values.target === "nuclei" || values.target === "both" || (values.target === "auto" && (c.model()?.targets || []).includes("nuclei"));

        body.push(label("Measure", h("span", { class: "sq-meta", text: "every channel" })));
        body.push(h("div", { class: "sq-check is-fixed" }, icon("check"), h("span", {}, "Intensity (mean, sum), position, size and shape axes")));
        for (const [id, text, help] of MEASURE) {
            const off = id === "compartments" && !hasNuclei;
            body.push(h("label", { class: `sq-check${off ? " is-off" : ""}`, title: off ? "Needs nuclei: set Find to Nuclei or Both" : help },
                h("input", { type: "checkbox", disabled: off, checked: !off && st.measure.features.includes(id),
                    onchange: (e) => c.toggleFeature(id, e.target.checked) }),
                h("span", {}, text)));
        }
        body.push(h("label", { class: "sq-check", title: "Exact per-cell median and 95th percentile of every marker" },
            h("input", { type: "checkbox", checked: st.measure.percentiles, onchange: (e) => c.setMeasure({ percentiles: e.target.checked }) }),
            h("span", {}, "Median and 95th percentile")));

        body.push(label("Save", h("span", { class: "sq-meta", text: st.folder ? "chosen folder" : "next to the image" })));
        if (out) {
            Object.entries(out.files).forEach(([kind, path]) => body.push(h("div", { class: "sq-file", title: path },
                icon(kind === "table" ? "table" : "shapes"), h("span", { text: shortPath(path) }))));
            if (out.readOnly) body.push(h("div", { class: "sq-notice", text: `${shortPath(out.readOnly)} cannot be written to, so they go to Plexora's folder.` }));
            if (out.exists?.length) {
                body.push(label("If a file is already there"));
                body.push(segmented([["keep", "Keep both"], ["replace", "Replace"]], st.ifExists, (v) => c.set({ ifExists: v })));
            }
        }
        body.push(h("div", { class: "sq-folder" },
            h("input", { class: "plx-panel-field", type: "text", placeholder: "Another folder (optional)", value: st.folder || "",
                onchange: (e) => c.setFolder(e.target.value.trim()) })));
        body.push(h("p", { class: "sq-note", text: `Masks: ${({ zarr: "OME-Zarr", both: "OME-TIFF and OME-Zarr" })[out?.maskFormat] || "OME-TIFF"}; table: .${out?.tableFormat || "h5ad"}. Either can change in Settings.` }));
        const hello = st.status?.hello || {};
        const device = hello.devices?.cuda ? "CUDA GPU" : hello.devices?.mps ? "Apple GPU" : "CPU";
        body.push(h("p", { class: "sq-note", text: `Runs on this computer (${device}), tiles in parallel.` }));
        if (job?.state === "failed" || job?.state === "interrupted") {
            body.push(h("div", { class: "sq-notice is-error", text: job.state === "interrupted" ? "The last run stopped before it finished. Run again to resume it." : `The last run failed: ${job.error || "no reason given"}` }));
        }
        const blocking = (st.project?.problems || []).find((p) => ["no-image", "node", "multi", "approx"].includes(p.kind));
        if (blocking) body.push(h("div", { class: "sq-notice is-error", text: blocking.text }));
        return frame(c, "run", body, [
            h("button", { type: "button", class: "sq-button", onclick: () => c.go("preview") }, icon("chevron-left"), " Preview"),
            h("button", { type: "button", class: "sq-button is-primary", disabled: Boolean(blocking) || !c.model()?.installed || st.starting,
                onclick: () => c.startRun() }, st.starting ? "Starting…" : "Run"),
        ]);
    }

    const STAGES = { starting: "Starting", segment: "Finding cells", export: "Writing masks", quantify: "Measuring cells", write: "Writing the table" };

    function runningPage(c, job) {
        const p = job.progress || {};
        const fraction = typeof p.fraction === "number" ? p.fraction : null;
        const body = [
            h("div", { class: "sq-run-stage", text: job.state === "queued" ? "Waiting for the run before it" : (STAGES[job.stage] || job.stage || "Starting") }),
            h("div", { class: "sq-progress" }, h("div", { class: `sq-progress-bar${fraction === null ? " is-indeterminate" : ""}`, style: { width: fraction === null ? "30%" : `${Math.round(fraction * 100)}%` } })),
            h("div", { class: "sq-meta", text: [
                p.count !== undefined && p.total ? `${fmtCount(p.count)} of ${fmtCount(p.total)}` : null,
                p.elapsed ? `${fmtSeconds(p.elapsed)} in` : null,
            ].filter(Boolean).join(" · ") }),
            job.message && job.message !== STAGES[job.stage] ? h("p", { class: "sq-note", text: job.message }) : null,
            h("p", { class: "sq-note", text: "You can leave this page; the run goes on." }),
        ];
        return frame(c, "run", body, [
            h("button", { type: "button", class: "sq-button", disabled: Boolean(job.cancelling), onclick: () => c.cancelRun() },
                job.cancelling ? "Stopping…" : "Cancel"),
        ]);
    }

    function reviewPage(c) {
        const st = c.state;
        const job = st.job;
        const body = [];
        if (!job || job.state !== "done") {
            body.push(h("p", { class: "sq-empty", text: job ? (job.state === "failed" ? `The run failed: ${job.error || ""}` : "The run has not finished.") : "Nothing has run yet." }));
            return frame(c, "review", body, h("button", { type: "button", class: "sq-button", onclick: () => c.go("run") }, icon("chevron-left"), " Run"));
        }
        const f = job.files || {};
        body.push(h("div", { class: "sq-big" }, h("span", { class: "sq-big-num", text: fmtCount(f.cells_count) }), h("span", { class: "sq-meta", text: " cells measured" })));
        if (job.steps) body.push(h("p", { class: "sq-note", text: Object.entries(job.steps).map(([k, v]) => `${k} ${fmtSeconds(v)}`).join(" · ") }));
        const px = f.pixel || {};
        if (px.units === "px") body.push(h("p", { class: "sq-note", text: "In pixels: the image has no pixel size, and the nuclei could not give one." }));
        else if (px.source === "estimated") body.push(h("p", { class: "sq-note", text: `Pixel size estimated from the nuclei: ${Number(px.value).toPrecision(2)} µm (about ±20%).` }));
        body.push(label("Files"));
        for (const kind of ["cells", "nuclei", "masks", "table"]) {
            if (!f[kind]) continue;
            body.push(h("div", { class: "sq-file", title: f[kind] }, icon(kind === "table" ? "table" : "shapes"), h("span", { text: shortPath(f[kind]) }),
                h("button", { type: "button", class: "sq-icon-button", title: "Copy the path", "aria-label": "Copy the path",
                    onclick: () => navigator.clipboard?.writeText(f[kind]) }, icon("copy"))));
        }
        const attached = job.attached || {};
        const inProject = st.used === job.id || attached.state === "attached";
        if (inProject) {
            body.push(h("div", { class: "sq-notice is-ok", text: (attached.replaced ? "These replaced this project's mask and cell table; the old files are still on disk. " : "Added to this project. ")
                + "Show the cells with Outlines or Filled under Cells, at the bottom of the sidebar." }));
        } else if (!job.attached) {
            body.push(h("p", { class: "sq-note", text: "Adding to this project…" }));
        } else if (attached.state === "failed") {
            body.push(h("div", { class: "sq-notice is-error", text: `Could not add these to the project: ${attached.reason || ""}` }));
        }
        if (st.useError) body.push(h("div", { class: "sq-notice is-error", text: st.useError }));
        body.push(h("div", { class: "layer-card-actions sq-actions" },
            h("a", { class: "layer-card-action", href: c.ctx.url(`plugins/scimap/notebook?project=${encodeURIComponent(c.ctx.datasource)}`) }, "Single-cell analysis"),
            h("button", { type: "button", class: "layer-card-action", onclick: () => { c.state.job = null; c.go("model"); } }, "Run again")));
        // Only a failed attach is left to the person: try again.
        const retry = attached.state === "failed" && !inProject;
        return frame(c, "review", body, retry
            ? h("button", { type: "button", class: "sq-button is-primary", disabled: st.using,
                onclick: () => c.useRun() }, st.using ? "Adding…" : "Try again")
            : null);
    }

    window.SegquantPages = { STEPS, h, icon, segmented, paramField, shown, fmtSeconds, fmtCount, shortPath,
        render: { model: modelPage, preview: previewPage, run: runPage, review: reviewPage } };
})();

/* Segment & Quantify: the step pages that float on the right of the image.
 *
 * One page at a time, drawn from the controller's state by plain functions;
 * nothing here keeps state of its own, so redrawing is always safe.
 *
 *   Model    the model (a dropdown, Manage models beside it), its inputs,
 *            what to find, "Grow each nucleus" when that is Nuclei, and the
 *            model's own settings from SCIMAP Pro's parameter list.
 *   Preview  "Preview this view": outlines over the image, the numbers under
 *            them, out of date after any change.
 *   Run      what to measure, where the files go (beside the image, named
 *            after it), then the run itself.
 *   Review   what came out; the run is already in the project.
 *
 * The look (owner's mockups, 2026-12-13), the same on every step:
 *   - the header counts the step and shows it as dots on a line;
 *   - a section opens with a caption: a muted icon, the name in capitals,
 *     and on the right a pill (a state, or an action such as Reset);
 *   - what a section holds sits in rounded, bordered cards; adding is a
 *     dashed box with a "+";
 *   - a choice among a few is a segmented control, each option with an icon;
 *   - a setting is a row: icon, name, (i) with its help, then its control
 *     (a slider with its value in a box, a stepper with its unit, a switch);
 *     groups of settings are cards, a further group folds inside them;
 *   - the footer says one fact with an icon on the left, and the next step
 *     on the right: icon, name, chevron.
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
        for (const child of children.flat(Infinity)) {
            if (child === null || child === undefined || child === false) continue;
            el.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
        }
        return el;
    }

    const icon = (name, extra = "") => h("span", { class: `fas fa-${name} ${extra}`.trim(), "aria-hidden": "true" });
    const ricon = (name, extra = "") => h("span", { class: `far fa-${name} ${extra}`.trim(), "aria-hidden": "true" });

    // -- the parts every page is built from ------------------------------------------

    /** A section's caption: icon, NAME, and on the right a pill or an action. */
    const caption = (iconName, text, right) => h("div", { class: "sq-cap" },
        icon(iconName, "sq-cap-icon"), h("span", { class: "sq-cap-text", text }),
        right ? h("span", { class: "sq-cap-right" }, right) : null);
    /** A pill: a state, or with `onclick` an action. */
    const pill = (text, onclick, title) => onclick
        ? h("button", { type: "button", class: "sq-pill is-action", title: title || null, onclick }, text)
        : h("span", { class: "sq-pill", title: title || null, text });
    const card = (extra, ...children) => h("div", { class: `sq-card ${extra || ""}`.trim() }, children);
    const rule = () => h("div", { class: "sq-rule", role: "presentation" });
    const action = (text, onclick, extra = {}) => h("button", { type: "button", class: "sq-action", onclick, ...extra }, text);
    /** (i) beside a name; its help is the tooltip. */
    const info = (text) => (text ? h("span", { class: "sq-info", "data-tooltip": text, tabindex: "0", role: "note", "aria-label": text,
        onclick: (e) => e.preventDefault() }, ricon("circle-question")) : null);
    const button = (text, onclick, { primary = false, lead = null, trail = null, disabled = false, title = null } = {}) =>
        h("button", { type: "button", class: `sq-button${primary ? " is-primary" : ""}`, disabled, title, onclick },
            lead ? icon(lead) : null, h("span", { text }), trail ? icon(trail) : null);
    const meta = (iconName, text, title) => h("span", { class: "sq-foot-meta", title: title || null },
        iconName ? icon(iconName) : null, h("span", { text }));
    const notice = (kind, text) => h("div", { class: `sq-notice${kind ? ` is-${kind}` : ""}` },
        icon(kind === "error" ? "circle-exclamation" : kind === "ok" ? "circle-check" : "circle-info"), h("span", { text }));

    /** Choices with icons: [[id, text, icon], ...]. */
    function segmented(choices, value, onPick, { disabled = {} } = {}) {
        return h("div", { class: "cell-mode-options sq-seg", role: "radiogroup" },
            choices.map(([id, text, iconName]) => h("button", {
                type: "button", class: `cell-mode-option${id === value ? " is-active" : ""}`, role: "radio",
                "aria-checked": String(id === value), disabled: Boolean(disabled[id]),
                title: disabled[id] || null, onclick: () => onPick(id),
            }, iconName ? icon(iconName) : null, h("span", { text }))));
    }

    /** A card that folds: icon, name, a note, the chevron on the right. */
    function collapse(iconName, name, open, onToggle, body, note, { flat = false } = {}) {
        return h("div", { class: `sq-collapse${open ? " is-open" : ""}${flat ? " is-flat" : ""}` },
            h("button", { type: "button", class: "sq-collapse-head", "aria-expanded": String(open), onclick: onToggle },
                iconName ? icon(iconName, "sq-collapse-icon") : icon("chevron-down", "sq-collapse-chev is-lead"),
                h("span", { class: "sq-collapse-name", text: name }),
                note ? h("span", { class: "sq-pill", text: note }) : null,
                iconName ? icon("chevron-down", "sq-collapse-chev") : null),
            open ? h("div", { class: "sq-collapse-body" }, body) : null);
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
    const baseName = (p) => String(p || "").split(/[\\/]/).pop();

    // -- the model's settings, from SCIMAP Pro's Param list ----------------------------

    const unitText = (unit) => (unit === "um" ? "µm" : unit || "");

    /** A setting's icon, from words in its name; a sliders icon otherwise. */
    const PARAM_ICONS = [
        [/seed.*(dist|spac)|spacing/i, "grip"], [/seed/i, "braille"], [/mask/i, "layer-group"],
        [/overlap/i, "object-ungroup"], [/foreground|prob/i, "circle-half-stroke"], [/mean|intensity/i, "wave-square"],
        [/window|tile|size.*px|patch/i, "expand"], [/small|min.*(size|area)|area/i, "bullseye"],
        [/fragment|remove|clean/i, "trash-can"], [/diam|radius|scale/i, "ruler-horizontal"],
        [/flow|cellprob/i, "water"], [/norm|percentile/i, "chart-simple"], [/channel/i, "layer-group"],
    ];
    const paramIcon = (param) => (PARAM_ICONS.find(([re]) => re.test(`${param.name} ${param.label || ""}`)) || [null, "sliders"])[1];

    /** A number with up and down steps and its unit after the box. */
    function stepper({ id, value, min, max, step, unit, label, placeholder, onChange }) {
        const input = h("input", { class: "sq-stepper-input", type: "number", id, "aria-label": label,
            min: min ?? null, max: max ?? null, step: step ?? "any", value: value ?? "",
            placeholder: placeholder || null,
            onchange: (e) => onChange(e.target.value === "" ? null : Number(e.target.value)) });
        const nudge = (dir) => {
            const by = Number(step) > 0 ? Number(step) : 1;
            let next = (input.value === "" ? Number(min ?? 0) : Number(input.value)) + dir * by;
            if (min !== null && min !== undefined) next = Math.max(Number(min), next);
            if (max !== null && max !== undefined) next = Math.min(Number(max), next);
            next = Number(next.toFixed(6));
            input.value = String(next);
            onChange(next);
        };
        return h("div", { class: "sq-stepper-group" },
            h("div", { class: "sq-stepper" }, input,
                h("div", { class: "sq-stepper-btns" },
                    h("button", { type: "button", tabindex: "-1", "aria-label": `More ${label}`, onclick: () => nudge(1) }, icon("chevron-up")),
                    h("button", { type: "button", tabindex: "-1", "aria-label": `Less ${label}`, onclick: () => nudge(-1) }, icon("chevron-down")))),
            unit ? h("span", { class: "sq-unit", text: unit }) : null);
    }

    function paramField(param, value, onChange, idPrefix = "sq_param_") {
        const current = value === undefined ? param.default : value;
        const id = `${idPrefix}${param.name}`;
        const name = param.label || param.name;
        const unit = unitText(param.unit);
        let control;
        if (param.kind === "toggle" || param.type === "bool") {
            control = h("label", { class: "sq-switch" },
                h("input", { type: "checkbox", id, checked: Boolean(current), onchange: (e) => onChange(e.target.checked) }),
                h("span", { class: "sq-switch-track" }));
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
            control = stepper({ id, value: current, min: param.min, max: param.max,
                step: param.step ?? (param.type === "int" ? 1 : "any"), unit, label: name,
                placeholder: current === null || current === undefined ? "Auto" : null, onChange });
        }
        const changed = value !== undefined && value !== param.default;
        return h("div", { class: `sq-prow${changed ? " is-changed" : ""}${param.kind === "slider" ? " has-slider" : ""}` },
            icon(paramIcon(param), "sq-prow-icon"),
            h("label", { class: "sq-prow-name", for: id }, h("span", { text: name }), info(param.help)),
            control);
    }

    function shown(param, values) {
        if (!param.showIf) return true;
        return Object.entries(param.showIf).every(([key, want]) => {
            const have = values[key] === undefined ? undefined : values[key];
            return Array.isArray(want) ? want.includes(have) : have === want;
        });
    }

    // -- the frame -------------------------------------------------------------------------

    function frame(c, step, body, foot) {
        const index = STEPS.indexOf(step);
        if (index < 0) return sideFrame(c, OTHER_TITLES[step] || step, body, foot);
        const dots = h("ol", { class: "sq-dots", "aria-label": "Steps" }, STEPS.map((s, i) => h("li", {},
            h("button", { type: "button", class: `sq-dot-step${i < index ? " is-done" : i === index ? " is-current" : ""}`,
                title: TITLES[s], "aria-label": TITLES[s], "aria-current": i === index ? "step" : null,
                onclick: () => c.go(s) }))));
        return h("div", { class: "sq-page-inner" },
            h("header", { class: "sq-page-head" },
                h("div", {},
                    h("div", { class: "sq-page-count" }, h("span", { text: `${index + 1} of ${STEPS.length}` }), dots),
                    h("h2", { class: "sq-page-title", text: TITLES[step] })),
                h("button", { type: "button", class: "sq-icon-button", title: "Fold the page", "aria-label": "Fold the page",
                    onclick: () => c.fold(true) }, icon("chevron-right"))),
            step === "run" ? null : batchStrip(c),
            h("div", { class: "sq-page-body" }, body),
            foot ? h("footer", { class: "sq-page-foot" }, foot) : null);
    }

    const OTHER_TITLES = { measure: "Measure a mask" };

    /** A page beside the four steps: its title and a way back to them, no dots. */
    function sideFrame(c, title, body, foot) {
        return h("div", { class: "sq-page-inner" },
            h("header", { class: "sq-page-head" },
                h("div", {},
                    h("div", { class: "sq-page-count" }, h("button", { type: "button", class: "sq-back-link",
                        onclick: () => c.go("model") }, icon("chevron-left"), h("span", { text: "Segment & Quantify" }))),
                    h("h2", { class: "sq-page-title", text: title })),
                h("button", { type: "button", class: "sq-icon-button", title: "Fold the page", "aria-label": "Fold the page",
                    onclick: () => c.fold(true) }, icon("chevron-right"))),
            h("div", { class: "sq-page-body" }, body),
            foot ? h("footer", { class: "sq-page-foot" }, foot) : null);
    }

    /** The way in to Measure a mask, at the top of the Model page (owner, 2026-12-15).
     *  The project has a mask: a card that names it. None: an underlined
     *  "Quantify from a mask" that opens the file explorer to choose one. */
    function measureEntry(c) {
        const mask = c.state.project?.mask;
        if (!mask) {
            return h("button", { type: "button", class: "sq-text-link", onclick: () => c.measureFromFile(),
                title: "Skip segmentation: choose a mask you already have and measure every cell in it" }, "Quantify from a mask");
        }
        return [
            h("button", { type: "button", class: "sq-measure-card", onclick: () => c.go("measure") },
                h("span", { class: "sq-measure-card-icon" }, icon("ruler-combined")),
                h("span", { class: "sq-measure-card-text" },
                    h("strong", { text: "Already have a mask? Measure it" }),
                    h("span", { text: `This project's mask: ${baseName(mask)}. Skips segmentation.` })),
                icon("chevron-right", "sq-measure-card-chev")),
            h("div", { class: "sq-or", role: "presentation" }, h("span", { text: "Or segment" })),
        ];
    }

    // -- before the model: the licence, then the setup --------------------------------------

    // Owner, 2026-12-13: Segment & Quantify runs SCIMAP Pro only under a SCIMAP
    // Pro license. Asked first, before a large download it would be useless without.
    function needsLicence(st) {
        const lic = st.status?.licence;
        return Boolean(lic && lic.known && !lic.licensed);
    }

    function licenceGate(c) {
        const lic = c.state.status?.licence || {};
        const tell = (event) => window.PlexoraPro?.tell?.(event, "segquant.mask.run");
        // Once an opening of the tool: the card is drawn again with every render.
        if (!c.lockTold) { c.lockTold = true; tell("locked"); }
        const lede = lic.tier === "expired" ? "Your SCIMAP Pro license has ended."
            : lic.tier === "invalid" ? "The SCIMAP Pro license on this computer could not be verified."
                : "Segment & Quantify runs SCIMAP Pro, a separate product with its own license.";
        return [
            caption("key", "SCIMAP Pro license", pill(lic.tier === "expired" ? "Ended" : "Needed")),
            card("sq-card-pad", h("p", { class: "sq-lede", text: lede }),
                h("div", { class: "sq-gate-actions" },
                    button("Add license", () => { tell("lock_clicked"); c.licenceDialog(); }, { primary: true, lead: "key" }),
                    button("Start a 30-day trial", () => { tell("lock_clicked"); c.startTrial(); }, { lead: "clock" }))),
            h("div", { class: "sq-meta-row" },
                lic.purchase_url ? h("a", { class: "sq-action", href: lic.purchase_url, target: "_blank", rel: "noopener",
                    onclick: () => { tell("lock_clicked"); tell("checkout"); } }, "Purchase license") : h("span"),
                action("Check again", () => c.checkSetup())),
            h("p", { class: "sq-note", text: "Already licensed in SCIMAP Pro on this computer? Plexora finds it on its own. The same license unlocks Analyze." }),
        ];
    }

    const STAGE_ICON = { done: "circle-check", running: "spinner", failed: "circle-xmark", cancelled: "circle-xmark", waiting: "circle" };

    /** Before the first answer about this computer's SCIMAP Pro: a neutral
     *  wait, never the setup page (it read as "not installed" for the few
     *  seconds the worker takes to start). */
    function checkingView() {
        return [
            caption("microchip", "This computer", pill("Checking…")),
            card("sq-list", h("div", { class: "sq-stage is-running" }, icon("spinner", "fa-spin"),
                h("span", { text: "Starting SCIMAP Pro" }))),
        ];
    }

    // The setup's body; its button sits in the page's footer, as every step's does.
    function setupView(c) {
        const st = c.state;
        const s = st.status || {};
        const job = s.setup;
        const body = [];
        if (job && job.state === "running") {
            body.push(caption("download", "Setting up", pill(`Step ${Math.max(0, job.stages.findIndex((x) => x.state === "running")) + 1} of ${job.stages.length}`)));
            body.push(card("sq-list", job.stages.map((stage) => h("div", { class: `sq-stage is-${stage.state}` },
                icon(STAGE_ICON[stage.state] || "circle", stage.state === "running" ? "fa-spin" : ""),
                h("span", { text: stage.label })))));
            body.push(h("p", { class: "sq-setup-line", text: job.line || "Starting…", title: job.line || "" }));
            body.push(h("p", { class: "sq-note", text: "You can keep working in Plexora meanwhile." }));
            return body;
        }
        if (!s.canSetUp) {
            // A Python the person chose (Settings or PLEXORA_SEGMENT_PYTHON) that does not work.
            body.push(caption("triangle-exclamation", "Segmentation Python", pill("Not working")));
            body.push(notice("error", s.error || "The Python chosen for segmentation cannot run it."));
            body.push(h("p", { class: "sq-note", text: `${s.python}, from ${s.origin === "settings" ? "Settings › Segment & Quantify" : s.origin}. Install SCIMAP Pro's segmentation there, or clear that choice and Plexora sets it up itself.` }));
            body.push(h("code", { class: "sq-code", text: s.install || 'pip install "scimappro[segment]"' }));
            return body;
        }
        body.push(caption("download", "Set up segmentation", job && job.state === "failed" ? pill("Stopped") : pill("Needed")));
        if (job && job.state === "failed") {
            body.push(notice("error", job.error || "Setup stopped."));
            body.push(action(st.setupLogOpen ? "Hide pip's output" : "Show pip's output", () => { st.setupLogOpen = !st.setupLogOpen; c.render(); }));
            if (st.setupLogOpen) body.push(h("pre", { class: "sq-code sq-setup-log", text: (job.log || []).join("\n") }));
        } else {
            body.push(card("sq-list",
                [["cube", "PyTorch and SCIMAP Pro's segmentation"], ["folder-open", "In a folder of Plexora's own"], ["download", "Then InstanSeg, the default model"]]
                    .map(([i, t]) => h("div", { class: "sq-stage" }, icon(i), h("span", { text: t })))));
            if (job && job.state === "cancelled") body.push(h("p", { class: "sq-note", text: "Cancelled; nothing was changed." }));
        }
        body.push(collapse("terminal", "Use your own Python", Boolean(st.ownPythonOpen), () => { st.ownPythonOpen = !st.ownPythonOpen; c.render(); }, [
            h("p", { class: "sq-note", text: "Install it in your environment, then choose that Python in Settings › Segment & Quantify." }),
            h("code", { class: "sq-code", text: s.install || 'pip install "scimappro[segment]"' }),
        ], null, { flat: true }));
        return body;
    }

    function setupFoot(c) {
        const s = c.state.status || {};
        const job = s.setup;
        if (job && job.state === "running") {
            return [meta("clock", `${fmtSeconds(job.seconds)} elapsed`), button("Cancel", () => c.cancelSetup(), { lead: "xmark" })];
        }
        if (!s.canSetUp) return [button("Check again", () => c.checkSetup(), { lead: "rotate-right" })];
        return [meta("download", "About 1 GB · a few minutes", "More on Linux with an NVIDIA GPU"),
            button(job && job.state === "failed" ? "Try again" : "Set up", () => c.startSetup(), { primary: true, lead: "download", trail: "chevron-right" })];
    }

    // -- 1. Model ------------------------------------------------------------------------------

    /** "InstanSeg fluorescence (nuclei and cells)" -> "InstanSeg fluorescence". */
    function shortName(m) {
        return String(m.title || m.id).split(" (")[0].trim();
    }

    /** 0 fluorescence, 1 brightfield, 2 the person's own. A model reading both
     *  (Cellpose-SAM, CellSAM) sits with fluorescence. */
    function modelGroup(m) {
        // Weights registered for a listed model (Cellpose, StarDist…) keep it in its group.
        if (m.origin && m.origin !== "registry" && !m.source?.package) return 2;
        const kinds = Array.isArray(m.modalities) ? m.modalities : String(m.modalities || "").split(/,\s*/);
        const fluo = kinds.some((k) => k === "fluorescence" || k === "multiplexed");
        return !fluo && kinds.includes("brightfield") ? 1 : 0;
    }

    const ADD_MODELS = "__add_models";
    const FIND_ICONS = { nuclei: "circle-dot", cells: "draw-polygon", both: "object-ungroup", auto: "wand-magic-sparkles" };

    function modelPage(c) {
        const st = c.state;
        if (!st.status) return frame(c, "model", checkingView());
        if (needsLicence(st)) return frame(c, "model", licenceGate(c));
        if (!st.status.ready) return frame(c, "model", setupView(c), setupFoot(c));
        const model = c.model();
        // Only models that can run now, grouped by what each reads; "Add models…"
        // at the foot opens Manage models. A chosen model that is not installed
        // (a draft from before) stays listed, with a ring, so the field names it.
        const option = (m) => h("option", { value: m.id, selected: m.id === st.modelId, title: m.title || m.id,
            "data-dot": m.installed ? null : "off", "data-dot-title": m.installed ? null : "Not installed",
            "data-muted": m.installed ? null : true }, shortName(m));
        const groups = [["Fluorescence", []], ["Brightfield (H&E, IHC)", []], ["Your own", []]];
        for (const m of st.models || []) {
            if (m.installed || m.id === st.modelId) groups[modelGroup(m)][1].push(m);
        }
        const select = h("select", { class: "plx-panel-field sq-model-select", "aria-label": "Model", "data-list-class": "sq-dd-list",
            onchange: (e) => {
                // A browser without Plexora's dropdown picks the action as a value.
                if (e.target.value === ADD_MODELS) { e.target.value = st.modelId || ""; c.openModels(null, "get"); return; }
                c.chooseModel(e.target.value);
            } },
            groups.some(([, list]) => list.some((m) => m.id === st.modelId)) ? null
                : h("option", { value: "", selected: true, disabled: true, hidden: true }, "Choose a model"),
            groups.filter(([, list]) => list.length).map(([label, list]) => h("optgroup", { label }, list.map(option))),
            h("option", { value: ADD_MODELS, "data-action": "add-models" }, "Add models…"));
        select.addEventListener("plexora-select-action", () => c.openModels(null, "get"));

        const missing = model && !model.installed;
        const body = [
            measureEntry(c),
            h("div", { class: "sq-model-row" },
                h("div", { class: "sq-model-field" }, h("span", { class: "sq-model-icon", "aria-hidden": "true" }, icon("layer-group")), select),
                h("button", { type: "button", class: "sq-square-button", title: "Manage models", "aria-label": "Manage models",
                    onclick: () => c.openModels() }, icon("sliders"))),
        ];
        if (missing) {
            body.push(h("div", { class: "sq-meta-row" },
                h("span", { class: "sq-meta is-warn", text: "Not installed" }),
                action("Get it", () => c.openModels(model.id))));
        }
        if (model?.error) body.push(notice("error", model.error));

        // Inputs
        body.push(rule());
        body.push(caption("image", "Inputs",
            st.recommending ? pill("Choosing…")
                : st.channelsEdited ? pill("Reset", () => c.recommend(true), "Back to the recommended channels")
                    : pill("Recommended")));
        body.push(inputs(c, model));

        // Find, and Grow each nucleus when Find is Nuclei
        const settings = model?.segmentSettings || [];
        const values = c.values();
        const find = [];
        for (const param of settings) {
            if (!shown(param, values)) continue;
            if (param.name === "target") {
                find.push(h("div", { class: "sq-find" },
                    h("span", { class: "sq-find-label" }, icon("crosshairs", "sq-cap-icon"), h("span", { class: "sq-cap-text", text: param.label || "Find" })),
                    segmented((param.choices || []).map((v) => [v, v[0].toUpperCase() + v.slice(1), FIND_ICONS[v]]),
                        values.target, (v) => c.set({ target: v }))));
            } else if (param.name === "cellExpansion") {
                const px = !st.project?.pixelSize;
                find.push(h("div", { class: "sq-prow is-bare" },
                    icon("up-right-and-down-left-from-center", "sq-prow-icon"),
                    h("label", { class: "sq-prow-name", for: "sq_grow" }, h("span", { text: "Grow each nucleus" }), info(param.help)),
                    stepper({ id: "sq_grow", value: st.cellExpansion, min: 0, max: px ? 100 : param.max,
                        step: px ? 1 : (param.step ?? 0.5), unit: px ? "px" : "µm", label: "Grow each nucleus",
                        placeholder: "0", onChange: (v) => c.set({ cellExpansion: v }) })));
            } else {
                find.push(paramField(param, st.params[param.name], (v) => c.setParam(param.name, v)));
            }
        }
        if (find.length) body.push(rule(), ...find);

        // The model's own settings: a card that folds, the core ones first, More inside
        const params = (model?.params || []).filter((p) => shown(p, values));
        const basic = params.filter((p) => p.group !== "advanced");
        const advanced = params.filter((p) => p.group === "advanced");
        if (basic.length || advanced.length) {
            const changed = Object.keys(st.params).length;
            const rows = [];
            if (basic.length) {
                rows.push(h("div", { class: "sq-subcap", text: "Core parameters" }));
                rows.push(card("sq-list", basic.map((p) => paramField(p, st.params[p.name], (v) => c.setParam(p.name, v)))));
            }
            if (advanced.length) {
                rows.push(collapse(null, "More", Boolean(st.moreOpen), () => { st.moreOpen = !st.moreOpen; c.render(); },
                    h("div", { class: "sq-list" }, advanced.map((p) => paramField(p, st.params[p.name], (v) => c.setParam(p.name, v))))));
            }
            if (changed) rows.push(h("div", { class: "sq-meta-row" }, h("span"), action("Reset to defaults", () => c.resetParams())));
            body.push(rule());
            body.push(collapse("gear", "Settings", Boolean(st.settingsOpen), () => { st.settingsOpen = !st.settingsOpen; c.render(); },
                rows, changed ? `${changed} changed` : null, { flat: true }));
        }

        const pixel = [pixelMeta(c), modelScaleMeta(c)];
        const ready = model && model.installed;
        return frame(c, "model", body, [pixel,
            button("Preview", () => c.go("preview"), { primary: true, lead: "eye", trail: "chevron-right", disabled: !ready })]);
    }

    /** The footer's pixel size. From the file it is a fact; missing (or typed
     *  here before) it is a value to click and type, saved as the scale bar's is. */
    function pixelMeta(c) {
        const st = c.state;
        const p = st.project || {};
        const editable = !p.pixelSize || p.pixelSizeSource === "manual";
        if (!editable) return meta("expand", `${Number(p.pixelSize).toPrecision(3)} µm/px`, "Pixel size, from the image file");
        if (st.editPixel) {
            const input = h("input", { class: "sq-inline-input", type: "text", inputmode: "decimal", placeholder: "0.325",
                value: p.pixelSize ?? "", "aria-label": "Microns per pixel",
                onkeydown: (e) => {
                    if (e.key === "Enter") { e.preventDefault(); e.target.blur(); }
                    if (e.key === "Escape") { st.editPixel = false; st.pixelError = null; e.target.dataset.cancel = "1"; c.render(); }
                },
                onblur: (e) => { if (!e.target.dataset.cancel) c.setPixelSize(e.target.value); } });
            setTimeout(() => { input.focus(); input.select(); });
            return h("span", { class: "sq-foot-meta is-editing", title: st.pixelError || null },
                icon("expand"), input, h("span", { class: "sq-unit", text: "µm/px" }),
                st.pixelError ? h("span", { class: "sq-foot-error", text: "!" }) : null);
        }
        return h("button", { type: "button", class: "sq-foot-meta is-editable",
            "data-tooltip": p.pixelSize ? "Pixel size, as set here. Click to change." : "The image file gives no pixel size. Click to set it; without one, SCIMAP Pro estimates it from the nuclei.",
            onclick: () => { st.editPixel = true; c.render(); } },
            icon("expand"), h("span", { text: p.pixelSize ? `${Number(p.pixelSize).toPrecision(3)} µm/px` : "Set µm/px" }));
    }

    /** The model scale Auto-optimise set, if any: click to go back to the file's. */
    function modelScaleMeta(c) {
        const v = c.state.modelPixelSize;
        if (!v) return null;
        return h("button", { type: "button", class: "sq-foot-meta is-editable",
            "data-tooltip": "Set by Auto-optimize settings: the model is told the nuclei's scale. Areas and distances keep the image's own. Click to use the image's scale again.",
            onclick: () => c.resetModelScale() },
            icon("wand-magic-sparkles"), h("span", { text: `model ${Number(v).toPrecision(3)}` }), icon("xmark"));
    }

    function inputs(c, model) {
        const st = c.state;
        const roles = model?.channels?.roles;
        const all = st.project?.channels || [];
        // One channel: a card with its dot, its name, its role and × to remove it.
        const row = (name, roleText, onRemove) => h("div", { class: "sq-chan-card" },
            h("span", { class: "sq-chan-dot", "aria-hidden": "true" }),
            h("span", { class: "sq-chan-name", text: name, title: name }),
            roleText ? h("span", { class: "sq-chan-role", text: roleText }) : null,
            h("button", { type: "button", class: "sq-kebab", "data-tooltip": "Remove", "aria-label": `Remove ${name}`, onclick: onRemove }, icon("xmark")));
        const adder = (onAdd, taken, what = "Add channel") => h("select", { class: "sq-add", "aria-label": what, "data-search": "always",
            onchange: (e) => { if (e.target.value) onAdd(e.target.value); } },
            h("option", { value: "", hidden: true, selected: true }, what),
            all.filter((n) => !taken.includes(n)).map((n) => h("option", { value: n }, n)));
        const roleOf = (name) => st.roles?.[name] || "";
        const unnamed = st.project?.unnamed
            ? h("p", { class: "sq-note", text: `${st.project.unnamed} unnamed channel${st.project.unnamed > 1 ? "s" : ""}, called channel_1, channel_2 …` })
            : null;

        if (Array.isArray(roles) && roles.length) {
            const groups = c.groups();
            return h("div", { class: "sq-inputs" }, roles.map((role, i) => h("div", { class: "sq-input-group" },
                h("div", { class: "sq-subcap", text: role }),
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

    // -- 2. Preview ------------------------------------------------------------------------------

    function previewPage(c) {
        const st = c.state;
        const body = [];
        const current = c.previewKeySettings();
        body.push(caption("eye", "This view", pill("Up to 2048 px")));
        // While it runs the card is a status with its own Cancel (a button
        // cannot hold another button).
        body.push(st.previewing
            ? h("div", { class: "sq-hero-button is-running", role: "status" },
                h("span", { class: "sq-hero-badge", "aria-hidden": "true" }, icon("spinner", "fa-spin")),
                h("span", { class: "sq-hero-text" },
                    h("strong", { text: st.previewCancelling ? "Stopping…" : "Segmenting this view…" }),
                    h("span", { text: "Exactly what the full run gives here." })),
                st.previewCancelling ? null : pill("Cancel", () => c.cancelPreview(), "Stop this preview"))
            : h("button", { type: "button", class: "sq-hero-button", onclick: () => c.previewView() },
                h("span", { class: "sq-hero-badge", "aria-hidden": "true" }, icon("crop-simple")),
                h("span", { class: "sq-hero-text" },
                    h("strong", { text: "Preview this view" }),
                    h("span", { text: "Exactly what the full run gives here." }))));
        if (st.previewError) body.push(notice("error", st.previewError));

        if (st.previews.length) {
            // Show follows what the Model step made: only the layers the latest
            // preview has, and none at all when it has one. Nuclei grown into
            // cells call the grown outlines "Grown", not "Cells".
            const latest = st.previews[st.previews.length - 1];
            const has = (t) => Boolean(latest.stats?.[t]);
            if (has("cells") && has("nuclei")) {
                const grown = latest.grown ?? (c.values().target === "nuclei");
                const value = has("cells") && has("nuclei") && ["cells", "nuclei", "cells,nuclei"].includes(st.show) ? st.show : "cells,nuclei";
                body.push(rule());
                body.push(h("div", { class: "sq-find" },
                    h("span", { class: "sq-find-label" }, icon("eye", "sq-cap-icon"), h("span", { class: "sq-cap-text", text: "Show" })),
                    segmented([["nuclei", "Nuclei", "circle-dot"], ["cells", grown ? "Grown" : "Cells", grown ? "up-right-and-down-left-from-center" : "draw-polygon"],
                        ["cells,nuclei", "Both", "object-ungroup"]], value, (v) => c.setShow(v))));
            }
            body.push(rule());
            body.push(optimiseBlock(c));
            body.push(rule());
            body.push(caption("images", "Previews", pill("Clear", () => c.clearPreviews(), "Remove every preview")));
            st.previews.slice().reverse().forEach((p, i) => {
                const stale = p.settingsJson !== current;
                const s = p.stats || {};
                const unit = p.pixelUnits ? "px²" : "µm²";
                const area = s.cells?.medianAreaUm2 ?? s.cells?.medianAreaPx ?? s.nuclei?.medianAreaUm2 ?? s.nuclei?.medianAreaPx;
                body.push(h("div", { class: `sq-item${stale ? " is-stale" : ""}${p.key === st.focus ? " is-focus" : ""}${p.key === st.freshKey ? " is-fresh" : ""}` },
                    h("button", { type: "button", class: "sq-item-main", onclick: () => c.focusPreview(p) },
                        h("span", { class: "sq-item-icon" }, icon("crop-simple")),
                        h("span", { class: "sq-item-text" },
                            h("strong", { text: `${st.previews.length - i}. ${p.region[2] - p.region[0]} × ${p.region[3] - p.region[1]} px` }),
                            h("span", { text: [
                                s.cells ? `${fmtCount(s.cells.count)} ${p.grown ? "grown cells" : "cells"}` : null,
                                s.nuclei ? `${fmtCount(s.nuclei.count)} nuclei` : null,
                                area ? `median ${Math.round(area)} ${s.cells?.medianAreaUm2 || s.nuclei?.medianAreaUm2 ? unit : "px²"}` : null,
                                s.cellsWithoutNucleus ? `${fmtCount(s.cellsWithoutNucleus)} without a nucleus` : null,
                                fmtSeconds(p.seconds),
                            ].filter(Boolean).join(" · ") }))),
                    stale ? pill("Update", () => c.previewRegion(p.region), "The settings changed since this preview") : null,
                    h("button", { type: "button", class: "sq-icon-button", title: "Remove", "aria-label": "Remove preview", onclick: () => c.removePreview(p.key) }, icon("xmark"))));
            });
        } else if (!st.previewing) {
            body.push(h("div", { class: "sq-empty-box" }, icon("magnifying-glass-plus"),
                h("span", { text: "Zoom to a typical area, then preview it. Try a crowded one too." })));
        }
        return frame(c, "preview", body, [
            button("Model", () => c.go("model"), { lead: "chevron-left" }),
            button("Run", () => c.go("run"), { primary: true, lead: "play", trail: "chevron-right" }),
        ]);
    }

    /** Auto-optimize settings: a wide button, then progress, then the grid
     *  (segquantGrid.js) and a card for the window picked there. It works on
     *  the focused preview's area, else the latest. */
    function optimiseBlock(c) {
        const st = c.state;
        const o = st.optimise;
        const pct = (v) => (v == null ? "?" : `${Math.round(v * 100)}%`);
        const um = (v) => `${Number(v).toPrecision(3)} µm/px`;
        const help = "Checks whether the nuclei match the image's pixel size, then tries seed thresholds from 0.7 down to 0.4 "
            + "on this area and shows them side by side. It suggests the highest one after which the nuclei stop covering "
            + "more of the nuclear stain; you choose. Nothing changes until you apply it.";
        const head = caption("wand-magic-sparkles", "Auto-optimize settings", info(help));

        if (!o) {
            const target = c.optimiseTarget();
            const applied = st.optimiseApplied && st.optimiseApplied.settingsJson === c.previewKeySettings() ? st.optimiseApplied : null;
            const which = target && st.previews.length > 1 ? `preview ${st.previews.indexOf(target) + 1}` : "this area";
            // Fine-tune model sits beside it (owner, 2026-12-13): settings first, then teaching the model.
            const tuneHelp = "When no setting fixes it: box a few hard places, correct every cell in them, and train "
                + "a copy of the model on your corrections. The original model stays as it is.";
            return h("div", { class: "sq-opt" },
                caption("wand-magic-sparkles", "Improve the result", info(`Auto-optimize settings: ${help} Fine-tune model: ${tuneHelp}`)),
                h("div", { class: "sq-improve" },
                    h("button", { type: "button", class: "sq-opt-go", disabled: !target || st.previewing, onclick: () => c.autoOptimise(),
                        title: `Find the best settings for ${which}` },
                        icon("wand-magic-sparkles"), h("span", { text: "Auto-optimize settings" })),
                    fineTuneButton(c)),
                applied ? h("div", { class: "sq-opt-done", role: "status" },
                    h("span", { class: "sq-opt-done-icon" }, icon("check")),
                    h("span", { class: "sq-opt-done-text" },
                        h("strong", { text: "New settings applied" }),
                        h("span", { text: [...applied.changes,
                            applied.nuclei[0] != null ? `${fmtCount(applied.nuclei[0])} → ${fmtCount(applied.nuclei[1])} nuclei here` : null]
                            .filter(Boolean).join(" · ") })),
                    pill("Undo", () => c.undoOptimise(), "Go back to the settings from before")) : null,
                h("p", { class: "sq-note", text: `Auto-optimize tries several settings on ${which}. Fine-tuning learns from cells you correct.` }));
        }
        if (o.running) {
            const of = o.total ? ` · ${o.done} of ${o.total}` : "";
            return h("div", { class: "sq-opt" }, head,
                h("div", { class: "sq-opt-card is-running" },
                    h("span", { class: "sq-opt-spin" }, icon("spinner", "fa-spin")),
                    h("span", { class: "sq-opt-title", text: o.cancelling ? "Stopping…" : `Trying settings${of}` }),
                    o.cancelling ? null : pill("Cancel", () => c.cancelOptimise(), "Stop after the setting being tried")));
        }
        if (o.error) {
            return h("div", { class: "sq-opt" }, head, notice("error", o.error),
                h("div", { class: "sq-opt-actions" }, button("Close", () => c.dismissOptimise())));
        }

        const r = o.result;
        const cur = r.current || {};
        const pick = c.optimiseTrial(o.pick) || cur;
        const isCurrent = pick.key === cur.key;
        const title = isCurrent ? "Your current settings" : pick.key === r.suggestion?.key ? "Suggested settings" : "Your choice";
        const lines = [];
        const pickScale = pick.modelPixelSize;
        if (pickScale && pickScale !== cur.modelPixelSize) {
            lines.push(h("p", { class: "sq-opt-line" }, icon("expand", "sq-opt-icon"),
                h("span", { text: `Model scale ${um(pickScale)}, from the nuclei's size; the file says ${um(r.scale.file)}. `
                    + "Areas and distances keep the file's." })));
        } else if (!pickScale && cur.modelPixelSize) {
            lines.push(h("p", { class: "sq-opt-line" }, icon("expand", "sq-opt-icon"), h("span", { text: `Back to the file's scale, ${um(r.scale.file)}` })));
        }
        if (pick.seed !== cur.seed) {
            lines.push(h("p", { class: "sq-opt-line" }, icon("seedling", "sq-opt-icon"),
                h("span", { text: `Seed threshold ${cur.seed.toFixed(2)} → ${pick.seed.toFixed(2)}` })));
        }
        lines.push(h("p", { class: "sq-opt-line" }, icon("circle-dot", "sq-opt-icon"),
            h("span", { text: isCurrent
                ? `${fmtCount(cur.objects)} nuclei · ${pct(cur.coverage)} of the stain covered`
                : `${fmtCount(cur.objects)} → ${fmtCount(pick.objects)} nuclei · stain covered ${pct(cur.coverage)} → ${pct(pick.coverage)}` })));
        if (!r.suggestion && isCurrent) {
            lines.push(h("p", { class: "sq-opt-line is-quiet" }, icon("check", "sq-opt-icon"), h("span", { text: "None of the settings tried covers more of the stain." })));
        }
        if (r.stillRising && pick.key === r.suggestion?.key) {
            lines.push(notice("warn", "Still finding more at 0.4, the lowest it tries. Look closely: some of the new objects may not be nuclei."));
        }
        if (r.scale?.file && !r.scale?.ok && r.scale?.reason) {
            lines.push(h("p", { class: "sq-opt-line is-quiet" }, icon("expand", "sq-opt-icon"), h("span", { text: `Scale not checked: ${r.scale.reason}.` })));
        }
        return h("div", { class: "sq-opt" }, head,
            h("div", { class: "sq-opt-card" },
                h("div", { class: "sq-opt-title", text: title }),
                lines,
                h("div", { class: "sq-opt-actions" },
                    button("Dismiss", () => c.dismissOptimise()),
                    button("Compare", () => c.openOptimiseGrid(), { lead: "table-cells-large" }),
                    isCurrent ? null : button("Apply", () => c.applyOptimise(), { primary: true, lead: "check" }))));
    }

    // -- 3. Run ----------------------------------------------------------------------------------

    const MEASURE = [
        ["shape", "Shape", "Perimeter, circularity, solidity", "shapes"],
        ["compartments", "Cell compartments", "Each marker in the nucleus, cytoplasm and membrane; needs nuclei", "circle-nodes"],
        ["polarization", "Polarity", "How far each marker sits off the cell's centre", "compass"],
    ];

    const switchRow = (iconName, name, help, checked, onChange, { disabled = false, title = null } = {}) =>
        h("label", { class: `sq-prow${disabled ? " is-off" : ""}`, title },
            icon(iconName, "sq-prow-icon"),
            h("span", { class: "sq-prow-name" }, h("span", { text: name }), info(help)),
            h("span", { class: "sq-switch" },
                h("input", { type: "checkbox", disabled, checked: !disabled && checked, onchange: (e) => onChange(e.target.checked) }),
                h("span", { class: "sq-switch-track" })));

    /** The dataset this image belongs to, when it has other images. */
    const datasetOf = (st) => ((st.project?.dataset?.projects || []).length > 1 ? st.project.dataset : null);

    /** Where the files go: the folder opens Plexora's file explorer, the name
     *  is typed in place. A dataset run names each image's files after it. */
    function saveCard(c, out) {
        const st = c.state;
        const dataset = st.scope === "dataset" && Boolean(datasetOf(st));
        const folderRow = h("div", { class: "sq-prow sq-save-row" },
            h("button", { type: "button", class: "sq-save-hit", onclick: () => c.chooseFolder(),
                "data-tooltip": out?.folder || "Choose a folder" },
                icon("folder", "sq-prow-icon"),
                h("span", { class: "sq-prow-name" },
                    h("span", { class: "sq-save-label", text: "Folder" }),
                    h("span", { class: `sq-save-value${st.folder ? " is-path" : ""}`, text: st.folder ? shortPath(st.folder)
                        : dataset ? "Next to each image" : "Next to the image" })),
                icon("ellipsis", "sq-save-more")),
            st.folder ? h("button", { type: "button", class: "sq-save-reset", title: dataset ? "Next to each image" : "Next to the image",
                "aria-label": "Save next to the image", onclick: () => c.setFolder("") }, icon("rotate-left")) : null);
        let nameRow;
        if (dataset) {
            nameRow = h("div", { class: "sq-prow is-fixed sq-save-row" }, icon("signature", "sq-prow-icon"),
                h("span", { class: "sq-prow-name" }, h("span", { class: "sq-save-label", text: "Name" }),
                    h("span", { class: "sq-save-value", text: "Each image's own" })),
                info(st.step === "measure" ? "Each image's table is named after the image" : "Each image's masks and table are named after the image"));
        } else if (st.editName) {
            const input = h("input", { class: "sq-inline-input sq-save-input", type: "text", spellcheck: "false",
                value: out?.stem || "", "aria-label": "File name",
                onkeydown: (e) => {
                    if (e.key === "Enter") { e.preventDefault(); e.target.blur(); }
                    if (e.key === "Escape") { st.editName = false; e.target.dataset.cancel = "1"; c.render(); }
                },
                onblur: (e) => { if (!e.target.dataset.cancel) c.setName(e.target.value); } });
            setTimeout(() => { input.focus(); input.select(); });
            nameRow = h("div", { class: "sq-prow sq-save-row is-editing" }, icon("signature", "sq-prow-icon"),
                h("span", { class: "sq-prow-name" }, h("span", { class: "sq-save-label", text: "Name" }), input));
        } else {
            nameRow = h("div", { class: "sq-prow sq-save-row" },
                h("button", { type: "button", class: "sq-save-hit", onclick: () => { st.editName = true; c.render(); },
                    "data-tooltip": "Click to rename; the endings are added for you" },
                    icon("signature", "sq-prow-icon"),
                    h("span", { class: "sq-prow-name" }, h("span", { class: "sq-save-label", text: "Name" }),
                        h("span", { class: "sq-save-value is-path", text: out?.stem || "" })),
                    icon("pen", "sq-save-more")),
                st.fileName ? h("button", { type: "button", class: "sq-save-reset", title: "The image's name",
                    "aria-label": "Use the image's name", onclick: () => c.setName("") }, icon("rotate-left")) : null);
        }
        const files = out && !dataset ? Object.entries(out.files).map(([kind, path]) => h("div", { class: "sq-file", title: path },
            icon(kind === "table" ? "table-cells" : "draw-polygon", "sq-file-icon"), h("span", { class: "sq-file-name", text: baseName(path) }))) : [];
        return card("sq-list sq-save", folderRow, nameRow,
            st.nameError ? h("div", { class: "sq-save-error", text: st.nameError }) : null,
            files.length ? h("div", { class: "sq-save-files" }, files) : null);
    }

    function runPage(c) {
        const st = c.state;
        const job = st.job;
        if (st.batch && !st.batch.finished) return batchPage(c, st.batch);
        if (job && !["done", "failed", "cancelled", "interrupted"].includes(job.state)) return runningPage(c, job);
        const body = [];
        const out = st.outputs;
        const dataset = datasetOf(st);
        const many = dataset && st.scope === "dataset" ? dataset.projects.length : 0;
        if (dataset) {
            body.push(caption("images", "Run on", info(`${dataset.name}: the same settings on every image, one after another. Each run is added to its own image.`)));
            body.push(segmented([["image", "This image", "image"], ["dataset", `Whole dataset · ${dataset.projects.length}`, "images"]],
                st.scope === "dataset" ? "dataset" : "image", (v) => c.setScope(v)));
            body.push(rule());
        }
        const values = c.values();
        const hasNuclei = values.target === "nuclei" || values.target === "both" || (values.target === "auto" && (c.model()?.targets || []).includes("nuclei"));

        body.push(caption("ruler-combined", "Measure", pill("Every channel")));
        body.push(card("sq-list",
            h("div", { class: "sq-prow is-fixed" }, icon("circle-check", "sq-prow-icon"),
                h("span", { class: "sq-prow-name" }, h("span", { text: "Intensity, position, size" }), info("Mean and sum of every marker, the centroid, area and shape axes: always measured")),
                h("span", { class: "sq-pill", text: "Always" })),
            MEASURE.map(([id, text, help, i]) => {
                const off = id === "compartments" && !hasNuclei;
                return switchRow(i, text, help, st.measure.features.includes(id), (on) => c.toggleFeature(id, on),
                    { disabled: off, title: off ? "Needs nuclei: set Find to Nuclei or Both" : null });
            }),
            switchRow("chart-simple", "Median and 95th percentile", "Exact per-cell median and 95th percentile of every marker",
                st.measure.percentiles, (on) => c.setMeasure({ percentiles: on }))));

        body.push(rule());
        body.push(caption("folder-open", "Save"));
        body.push(saveCard(c, out));
        if (out?.readOnly) body.push(notice("", `${shortPath(out.readOnly)} cannot be written to, so they go to Plexora's folder.`));
        if (out?.exists?.length || many) {
            body.push(h("div", { class: "sq-subcap", text: many ? "If an image's files are already there" : "If a file is already there" }));
            body.push(segmented([["keep", "Keep both", "copy"], ["replace", "Replace", "arrow-right-arrow-left"]], st.ifExists, (v) => c.set({ ifExists: v })));
        }
        const hello = st.status?.hello || {};
        const device = hello.devices?.cuda ? "CUDA GPU" : hello.devices?.mps ? "Apple GPU" : "CPU";
        body.push(card("sq-list",
            h("div", { class: "sq-prow is-fixed" }, icon("file-image", "sq-prow-icon"),
                h("span", { class: "sq-prow-name" }, h("span", { text: `${({ zarr: "OME-Zarr", both: "OME-TIFF + Zarr" })[out?.maskFormat] || "OME-TIFF"} · .${out?.tableFormat || "h5ad"}` }),
                    info("Mask and table formats; either can change in Settings › Segment & Quantify"))),
            h("div", { class: "sq-prow is-fixed" }, icon("microchip", "sq-prow-icon"),
                h("span", { class: "sq-prow-name" }, h("span", { text: `This computer · ${device}` }), info("Tiles run in parallel")))));
        const went = st.batch?.finished ? st.batch : null;
        if (went && ((went.counts || {}).failed || (went.counts || {}).interrupted)) body.unshift(batchSummary(c, went));
        else if (went) body.push(batchSummary(c, went));
        else if (job?.state === "failed" || job?.state === "interrupted") {
            body.unshift(notice("error", job.state === "interrupted" ? "The last run stopped before it finished. Run again to resume it." : `The last run failed: ${job.error || "no reason given"}`));
        }
        const blocking = (st.project?.problems || []).find((p) => ["no-image", "node", "multi", "approx"].includes(p.kind));
        if (blocking) body.push(notice("error", blocking.text));
        return frame(c, "run", body, [
            button("Preview", () => c.go("preview"), { lead: "chevron-left" }),
            button(st.starting ? "Starting…" : many ? `Run on ${many} images` : "Run", () => c.startRun(), { primary: true, lead: "play", trail: "chevron-right",
                disabled: Boolean(blocking) || !c.model()?.installed || st.starting }),
        ]);
    }

    const RUN_STATE = { queued: "Queued", starting: "Starting", running: "Running", done: "Done", failed: "Failed",
        cancelled: "Cancelled", interrupted: "Stopped" };
    const RUN_ICON = { queued: "clock", starting: "spinner", running: "spinner", done: "circle-check", failed: "circle-exclamation",
        cancelled: "circle-xmark", interrupted: "circle-pause" };

    /** One row per image of a dataset run. */
    function batchRows(c, batch) {
        return card("sq-list sq-batch", (batch.runs || []).map((r) => {
            const state = r.state || "queued";
            const pct = state === "running" && typeof r.progress?.fraction === "number" ? ` · ${Math.round(r.progress.fraction * 100)}%` : "";
            const cells = state === "done" && r.files?.cells_count !== undefined ? ` · ${fmtCount(r.files.cells_count)} cells` : "";
            return h("div", { class: `sq-batch-row is-${state}${r.project === c.ctx.datasource ? " is-here" : ""}`, title: r.error || null },
                icon(RUN_ICON[state] || "circle", `sq-batch-icon${["running", "starting"].includes(state) ? " fa-spin" : ""}`),
                h("span", { class: "sq-batch-name", text: r.project }),
                h("span", { class: "sq-batch-state", text: `${RUN_STATE[state] || state}${pct}${cells}` }));
        }), (batch.skipped || []).map((x) => h("div", { class: "sq-batch-row is-skipped", title: x.reason },
            icon("ban", "sq-batch-icon"), h("span", { class: "sq-batch-name", text: x.project }),
            h("span", { class: "sq-batch-state", text: "Left out" }))));
    }

    function batchPage(c, batch, step = "run") {
        const runs = batch.runs || [];
        const done = runs.filter((r) => ["done", "failed", "cancelled", "interrupted"].includes(r.state)).length;
        const running = runs.find((r) => r.state === "running");
        const fraction = runs.length ? (done + (running?.progress?.fraction || 0)) / runs.length : 0;
        const body = [
            caption("images", batch.kind === "measure" ? "Measuring the dataset" : "Running on the dataset", pill(`${done} of ${runs.length}`)),
            h("div", { class: "sq-progress" }, h("div", { class: "sq-progress-bar", style: { width: `${Math.round(fraction * 100)}%` } })),
            batchRows(c, batch),
            (batch.skipped || []).length ? h("p", { class: "sq-note", text: `${batch.skipped.length} left out: hover one for the reason.` }) : null,
            h("p", { class: "sq-note", text: "One image at a time. You can leave this page; the runs go on." }),
        ];
        return frame(c, step, body, [
            meta("images", batch.dataset?.name || "Dataset"),
            button("Cancel all", () => c.cancelBatch(), { lead: "xmark" }),
        ]);
    }

    /** A dataset run still going, on every page but Run's own list: which image
     *  of how many, what it is doing, and the way to the list. */
    function batchStrip(c) {
        const batch = c.state.batch;
        if (!batch?.id || batch.finished) return null;
        const runs = batch.runs || [];
        const finished = runs.filter((r) => ["done", "failed", "cancelled", "interrupted"].includes(r.state)).length;
        const at = runs.findIndex((r) => r.state === "running" || r.state === "starting");
        const now = at >= 0 ? runs[at] : null;
        const fraction = typeof now?.progress?.fraction === "number" ? now.progress.fraction : null;
        const stage = now ? (STAGES[now.stage] || RUN_STATE[now.state] || "Running") : null;
        const title = now ? `Image ${at + 1} of ${runs.length} · ${stage.toLowerCase()}` : `${finished} of ${runs.length} done · starting the next`;
        const total = runs.length ? (finished + (fraction || 0)) / runs.length : 0;
        return h("button", { type: "button", class: "sq-batch-strip", title: "See every image of this dataset run",
            onclick: () => c.go(batch.kind === "measure" ? "measure" : "run") },
            icon("spinner", "fa-spin sq-batch-strip-icon"),
            h("span", { class: "sq-batch-strip-text" },
                h("strong", { text: title + (fraction !== null ? ` · ${Math.round(fraction * 100)}%` : "") }),
                h("span", { text: now ? (now.project === c.ctx.datasource ? "This image" : now.project) : (batch.dataset?.name || "Dataset") })),
            h("span", { class: "sq-batch-strip-bar", "aria-hidden": "true" },
                h("span", { style: { width: `${Math.max(2, Math.round(total * 100))}%` } })),
            icon("chevron-right", "sq-batch-strip-go"));
    }

    function batchSummary(c, batch) {
        const counts = batch.counts || {};
        const parts = [counts.done ? `${counts.done} done` : null, counts.failed ? `${counts.failed} failed` : null,
            counts.cancelled ? `${counts.cancelled} cancelled` : null, counts.interrupted ? `${counts.interrupted} stopped` : null,
            (batch.skipped || []).length ? `${batch.skipped.length} left out` : null].filter(Boolean);
        // Why, once: images of one dataset mostly fail for the same reason, and a row's own is only on hover.
        const why = (batch.runs || []).find((r) => r.state === "failed" && r.error)?.error;
        return h("div", { class: "sq-batch-done" },
            notice(counts.failed || counts.interrupted ? "error" : "ok", `Last dataset run: ${parts.join(" · ")}.${why ? ` ${why}` : ""}`),
            batchRows(c, batch));
    }

    const STAGES = { starting: "Starting", segment: "Finding cells", export: "Writing masks", quantify: "Measuring cells", write: "Writing the table" };
    const RUN_STAGES = ["segment", "export", "quantify", "write"];
    const MEASURE_STAGES = ["quantify", "write"];

    function runningPage(c, job, step = "run") {
        const p = job.progress || {};
        const fraction = typeof p.fraction === "number" ? p.fraction : null;
        const STAGE_ORDER = job.kind === "measure" ? MEASURE_STAGES : RUN_STAGES;
        const at = STAGE_ORDER.indexOf(job.stage);
        const body = [
            caption("play", "Running", pill(job.state === "queued" ? "Queued" : fraction === null ? "Working" : `${Math.round(fraction * 100)}%`)),
            card("sq-list", STAGE_ORDER.map((key, i) => {
                const state = job.state === "queued" ? "waiting" : i < at ? "done" : i === at ? "running" : "waiting";
                return h("div", { class: `sq-stage is-${state}` },
                    icon(STAGE_ICON[state], state === "running" ? "fa-spin" : ""), h("span", { text: STAGES[key] }));
            })),
            h("div", { class: "sq-progress" }, h("div", { class: `sq-progress-bar${fraction === null ? " is-indeterminate" : ""}`, style: { width: fraction === null ? "30%" : `${Math.round(fraction * 100)}%` } })),
            job.message && job.message !== STAGES[job.stage] ? h("p", { class: "sq-note", text: job.message }) : null,
            h("p", { class: "sq-note", text: "You can leave this page; the run goes on." }),
        ];
        return frame(c, step, body, [
            meta("clock", [p.count !== undefined && p.total ? `${fmtCount(p.count)} of ${fmtCount(p.total)}` : null,
                p.elapsed ? `${fmtSeconds(p.elapsed)} elapsed` : null].filter(Boolean).join(" · ") || "Starting"),
            button(job.cancelling ? "Stopping…" : "Cancel", () => c.cancelRun(), { lead: "xmark", disabled: Boolean(job.cancelling) }),
        ]);
    }

    // -- Measure a mask: no segmentation, the table alone ------------------------------------------

    /** One mask to measure: the file, Change, and what is wrong with it. */
    function maskCard(c, kind) {
        const st = c.state;
        const path = kind === "cells" ? st.maskPath : st.nucleiPath;
        const problem = kind === "cells" ? st.maskProblem : st.nucleiProblem;
        const own = kind === "cells" && path && path === st.project?.mask;
        if (!path) {
            return h("button", { type: "button", class: "sq-add-box", onclick: () => c.chooseMask(kind) },
                icon("plus"), h("span", { text: kind === "cells" ? "Choose the cell mask…" : "Add a nuclei mask (optional)" }));
        }
        return card("sq-list sq-save",
            h("div", { class: "sq-prow sq-save-row" },
                h("button", { type: "button", class: "sq-save-hit", onclick: () => c.chooseMask(kind), "data-tooltip": path },
                    icon(kind === "cells" ? "draw-polygon" : "circle-dot", "sq-prow-icon"),
                    h("span", { class: "sq-prow-name" },
                        h("span", { class: "sq-save-label", text: kind === "cells" ? (own ? "This project's mask" : "Cell mask") : "Nuclei mask" }),
                        h("span", { class: "sq-save-value is-path", text: baseName(path) })),
                    icon("ellipsis", "sq-save-more")),
                h("button", { type: "button", class: "sq-save-reset", title: kind === "cells" ? "Clear" : "Leave out the nuclei mask",
                    "aria-label": "Clear", onclick: () => c.setMask(kind, "") }, icon("xmark"))),
            problem ? h("div", { class: "sq-save-error", text: problem }) : null);
    }

    function measurePage(c) {
        const st = c.state;
        if (!st.status) return frame(c, "measure", checkingView());
        if (needsLicence(st)) return frame(c, "measure", licenceGate(c));
        if (!st.status.ready) return frame(c, "measure", setupView(c), setupFoot(c));
        const job = st.job;
        if (st.batch && !st.batch.finished && st.batch.kind === "measure") return batchPage(c, st.batch, "measure");
        if (job?.kind === "measure" && !["done", "failed", "cancelled", "interrupted"].includes(job.state)) return runningPage(c, job, "measure");
        const dataset = datasetOf(st);
        const whole = Boolean(dataset) && st.scope === "dataset";
        const body = [];
        if (dataset) {
            body.push(caption("images", "Measure", info(`${dataset.name}: every image with a mask of its own, one after another. Each table is added to its own image.`)));
            body.push(segmented([["image", "This image", "image"], ["dataset", `Whole dataset · ${dataset.projects.length}`, "images"]],
                whole ? "dataset" : "image", (v) => c.setScope(v)));
            body.push(rule());
        }
        body.push(caption("draw-polygon", whole ? "Masks" : "Mask", info("A label image the size of its image: each cell's pixels hold its id, 0 is background. A TIFF, an OME-TIFF or a Zarr label image.")));
        let measurable = 0;
        if (whole) {
            const images = st.datasetMasks;
            measurable = (images || []).filter((x) => x.mask).length;
            const out = (images || []).filter((x) => !x.mask);
            body.push(card("sq-list sq-batch",
                h("div", { class: "sq-prow is-fixed" }, icon("draw-polygon", "sq-prow-icon"),
                    h("span", { class: "sq-prow-name" }, h("span", { text: "Each image's own mask" })),
                    h("span", { class: "sq-pill", text: images ? `${measurable} of ${images.length}` : "Checking…" })),
                out.map((x) => h("div", { class: "sq-batch-row is-skipped", title: x.problem },
                    icon("ban", "sq-batch-icon"), h("span", { class: "sq-batch-name", text: x.project }),
                    h("span", { class: "sq-batch-state", text: "Left out" })))));
            if (out.length) body.push(h("p", { class: "sq-note", text: `${out.length} left out: hover one for the reason. Add a mask to an image to include it.` }));
        } else {
            body.push(maskCard(c, "cells"));
            if (st.project?.maskProblem && !st.maskPath) body.push(notice("", `This project's mask cannot be measured: ${st.project.maskProblem}`));
            body.push(maskCard(c, "nuclei"));
        }

        const hasNuclei = !whole && Boolean(st.nucleiPath && !st.nucleiProblem);
        body.push(rule());
        body.push(caption("ruler-combined", "Measure", pill("Every channel")));
        body.push(card("sq-list",
            h("div", { class: "sq-prow is-fixed" }, icon("circle-check", "sq-prow-icon"),
                h("span", { class: "sq-prow-name" }, h("span", { text: "Intensity, position, size" }), info("Mean and sum of every marker, the centroid, area and shape axes: always measured")),
                h("span", { class: "sq-pill", text: "Always" })),
            MEASURE.map(([id, text, help, i]) => {
                const off = id === "compartments" && !hasNuclei;
                return switchRow(i, text, help, st.measure.features.includes(id), (on) => c.toggleFeature(id, on),
                    { disabled: off, title: off ? (whole ? "Needs a nuclei mask: measure one image at a time" : "Needs a nuclei mask") : null });
            }),
            switchRow("chart-simple", "Median and 95th percentile", "Exact per-cell median and 95th percentile of every marker",
                st.measure.percentiles, (on) => c.setMeasure({ percentiles: on }))));

        const out = st.outputs;
        body.push(rule());
        body.push(caption("folder-open", "Save"));
        body.push(saveCard(c, out));
        if (out?.readOnly) body.push(notice("", `${shortPath(out.readOnly)} cannot be written to, so the table goes to Plexora's folder.`));
        if (out?.exists?.length || whole) {
            body.push(h("div", { class: "sq-subcap", text: whole ? "If an image's table is already there" : "If the table is already there" }));
            body.push(segmented([["keep", "Keep both", "copy"], ["replace", "Replace", "arrow-right-arrow-left"]], st.ifExists, (v) => c.set({ ifExists: v })));
        }
        const went = st.batch?.finished && st.batch.kind === "measure" ? st.batch : null;
        // A run that failed is said first: at the end of the page it was under the fold, and nothing seemed to happen.
        if (went && ((went.counts || {}).failed || (went.counts || {}).interrupted)) body.unshift(batchSummary(c, went));
        else if (went) body.push(batchSummary(c, went));
        else if (job?.kind === "measure" && (job.state === "failed" || job.state === "interrupted")) {
            body.unshift(notice("error", job.state === "interrupted" ? "The last measurement stopped before it finished." : `The last measurement failed: ${job.error || "no reason given"}`));
        }
        if (st.measureError) body.unshift(notice("error", st.measureError));
        const blocking = (st.project?.problems || []).find((p) => ["no-image", "node", "multi", "approx"].includes(p.kind));
        if (blocking) body.push(notice("error", blocking.text));
        const ready = whole ? measurable > 0 : st.maskPath && !st.maskProblem && !st.nucleiProblem && !st.checkingMask;
        return frame(c, "measure", body, [
            button("Segment instead", () => c.go("model"), { lead: "chevron-left" }),
            button(st.starting ? "Starting…" : whole ? `Measure ${measurable} image${measurable === 1 ? "" : "s"}` : "Measure", () => c.startMeasure(), { primary: true, lead: "play", trail: "chevron-right",
                disabled: Boolean(blocking) || !ready || st.starting }),
        ]);
    }

    // -- 4. Review --------------------------------------------------------------------------------

    /** Opens the training view (segquantTrain.js). */
    function fineTuneButton(c, label = "Fine-tune model") {
        return h("button", { type: "button", class: "sq-opt-go", disabled: !c.model()?.installed,
            title: "Teach the model from cells you correct", onclick: () => c.train.show() },
            icon("graduation-cap"), h("span", { text: label }));
    }

    function reviewPage(c) {
        const st = c.state;
        const job = st.job;
        const body = [];
        // Mask correction and Revert (segquantEdit.js) take the page's parts as they are drawn here.
        const ui = { caption, pill, card, rule, notice, button, meta, action };
        c.edit?.load();
        if (!job || job.state !== "done") {
            body.push(h("div", { class: "sq-empty-box" }, icon(job?.state === "failed" ? "circle-exclamation" : "hourglass-half"),
                h("span", { text: job ? (job.state === "failed" ? `The run failed: ${job.error || ""}` : "The run has not finished.") : "Nothing has run yet." })));
            body.push(...(c.edit?.revertSection(ui) || []));
            return frame(c, "review", body, [button("Run", () => c.go("run"), { lead: "chevron-left" })]);
        }
        const f = job.files || {};
        const measured = job.kind === "measure";
        const edits = c.edit?.s?.info?.jobId === job.id ? c.edit.s.info : null;
        const cellsNow = edits?.cells ?? f.cells_count;
        const waiting = edits && c.edit.s.jobId === job.id ? c.edit.s.pending.length : 0;
        body.push(card("sq-hero",
            h("span", { class: "sq-hero-icon" }, icon("draw-polygon")),
            h("span", { class: "sq-hero-text" },
                h("strong", { class: "sq-big-num", text: fmtCount(cellsNow) }),
                h("span", { text: waiting ? `cells saved · ${waiting} change${waiting === 1 ? "" : "s"} not saved yet`
                    : edits?.applied?.length ? "cells, after corrections" : measured ? "cells measured" : "cells segmented and measured" }))));
        const px = f.pixel || {};
        if (px.units === "px") body.push(notice("", "In pixels: the image has no pixel size, and the nuclei could not give one."));
        else if (px.source === "estimated") body.push(notice("", `Pixel size estimated from the nuclei: ${Number(px.value).toPrecision(2)} µm (about ±20%).`));

        const attached = job.attached || {};
        const reverted = attached.state === "reverted" || Boolean(edits?.reverted);
        const inProject = !reverted && (st.used === job.id || attached.state === "attached");
        if (inProject && measured) {
            const same = attached.previous?.mask && attached.previous.mask === f.inputCells;
            body.push(notice("ok", same ? "The new table is this project's cell table now."
                : attached.replaced ? "This mask and its table replaced the project's own; the old files are still on disk."
                    : "This mask and its table are in this project now."));
        } else if (inProject) {
            body.push(notice("ok", (attached.replaced ? "These replaced this project's mask and cell table; the old files are still on disk. " : "Added to this project. ")
                + "Show the cells with Outlines or Filled under Cells, at the bottom of the sidebar."));
        } else if (!job.attached) {
            body.push(h("p", { class: "sq-note", text: "Adding to this project…" }));
        } else if (attached.state === "failed") {
            body.push(notice("error", `Could not add these to the project: ${attached.reason || ""}`));
        }
        if (st.useError) body.push(notice("error", st.useError));

        if (!reverted) {
            body.push(rule());
            body.push(caption("folder-open", "Files", job.steps ? pill(fmtSeconds(Object.values(job.steps).reduce((a, b) => a + (Number(b) || 0), 0)),
                null, Object.entries(job.steps).map(([k, v]) => `${k} ${fmtSeconds(v)}`).join(" · ")) : null));
            body.push(card("sq-list", ["cells", "nuclei", "masks", "table"].filter((kind) => f[kind]).map((kind) => h("div", { class: "sq-file", title: f[kind] },
                icon(kind === "table" ? "table-cells" : "draw-polygon", "sq-prow-icon"), h("span", { class: "sq-file-name", text: baseName(f[kind]) }),
                h("button", { type: "button", class: "sq-icon-button", title: "Copy the path", "aria-label": "Copy the path",
                    onclick: () => navigator.clipboard?.writeText(f[kind]) }, ricon("copy")))),
                // The mask it measured: the person's own, shown but never Plexora's to delete.
                ["inputCells", "inputNuclei"].filter((kind) => f[kind]).map((kind) => h("div", { class: "sq-file", title: f[kind] },
                    icon(kind === "inputCells" ? "draw-polygon" : "circle-dot", "sq-prow-icon"), h("span", { class: "sq-file-name", text: baseName(f[kind]) }),
                    h("span", { class: "sq-pill", text: "Your mask", title: "Measured, not changed; Revert and Delete leave it" })))));
            if (inProject && !measured) body.push(...(c.edit?.reviewSection(ui) || []));
        }

        body.push(rule());
        body.push(caption("arrow-right", "Next"));
        // An image of a dataset opens the whole dataset's notebook, not this image alone (owner, 2026-12-13).
        const dataset = datasetOf(st);
        const analysis = dataset ? `dataset=${encodeURIComponent(dataset.id)}` : `project=${encodeURIComponent(c.ctx.datasource)}`;
        body.push(h("div", { class: "sq-next" },
            // A reverted run left no table to analyse.
            reverted ? null : h("a", {
                class: "sq-next-card", href: c.ctx.url(`plugins/scimap/notebook?${analysis}`),
                title: dataset ? `Opens ${dataset.name}: all ${dataset.projects.length} images` : null,
            }, icon("chart-simple"), h("span", { text: dataset ? "Single-cell analysis · whole dataset" : "Single-cell analysis" })),
            h("button", { type: "button", class: "sq-next-card", onclick: () => { c.state.job = null; c.go(measured ? "measure" : "model"); } },
                icon("rotate-right"), h("span", { text: measured ? "Measure again" : "Run again" })),
            // Owner, 2026-12-13: Fine-tune model on the Review page too.
            reverted || measured ? null : h("button", { type: "button", class: "sq-next-card", onclick: () => c.train.show(),
                title: "Box the cells the model got wrong, correct them, and train a copy of the model on them" },
            icon("graduation-cap"), h("span", { text: "Fine-tune the model" }))));
        // Revert, at the end (owner, 2026-12-13): a confirmation lists every file first.
        body.push(...(c.edit?.revertSection(ui) || []));
        // Only a failed attach is left to the person: try again.
        const retry = attached.state === "failed" && !inProject;
        // While corrections wait, the footer is theirs: Discard and Save.
        const editFoot = inProject ? c.edit?.footer(ui) : null;
        if (editFoot) return frame(c, "review", body, editFoot);
        return frame(c, "review", body, retry
            ? [meta("circle-exclamation", "Not in the project"), button(st.using ? "Adding…" : "Try again", () => c.useRun(), { primary: true, lead: "rotate-right", disabled: st.using })]
            : [meta(reverted ? "rotate-left" : "circle-check", reverted ? "Reverted" : "In this project"), button("Model", () => { c.state.job = null; c.go("model"); }, { lead: "chevron-left" })]);
    }

    window.SegquantPages = { STEPS, h, icon, segmented, button, paramField, shown, fmtSeconds, fmtCount, shortPath, fineTuneButton,
        render: { model: modelPage, preview: previewPage, run: runPage, review: reviewPage, measure: measurePage } };
})();

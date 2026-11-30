// The parts Prepare's setup is built from, so its four steps are one page
// rather than four: a card with a head, a settings row (what it is on the
// left, its control on the right), a checkbox, a searchable dropdown, a
// fold, a status pill, a help dot and a path that shows its file name.
//
// Every control here is a button the page draws, never a native checkbox or
// <select>: the notebook's look holds in every browser and in the desktop
// app's window. Dropdowns are the notebook's shared list picker
// (ScimapUi.pickList), so a second press on the control closes it, as every
// other popover on the page does. Tooltips are core's (`data-tooltip`).
window.ScimapKit = (function () {
    "use strict";
    const { h, icon, tildePath } = window.ScimapDom;

    const reduced = () => window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    /** A card. `head` is {title, count, desc, actions, icon}; the body follows. */
    function card(options, ...body) {
        const o = options || {};
        const head = o.title ? h("header.sm-kit-card-head", null,
            o.icon ? tile(o.icon) : null,
            h("div.sm-kit-card-title", null,
                h("div.sm-kit-card-name", null, h("h3", null, o.title),
                    o.count !== undefined && o.count !== null ? badge(o.count) : null,
                    o.tip ? tip(o.title, o.tip) : null),
                o.desc ? h("p", null, o.desc) : null),
            o.actions ? h("div.sm-kit-card-actions", null, o.actions) : null) : null;
        return h("section.sm-kit-card" + (o.className ? "." + o.className : ""), o.attrs || null, head, ...body);
    }

    /**
     * A setting: an icon, its name and a line about it on the left, the
     * control on the right, and anything that belongs under it (a preview, a
     * diagram) below, lined up with the text.
     */
    function row(options) {
        const o = options || {};
        return h("div.sm-kit-row" + (o.icon ? "" : ".is-plain") + (o.className ? "." + o.className : ""), o.attrs || null,
            o.icon ? tile(o.icon) : null,
            h("div.sm-kit-row-text", null,
                h("div.sm-kit-row-name", null, h("strong", null, o.title), o.tag || null),
                o.desc ? h("p", null, o.desc) : null),
            o.control ? h("div.sm-kit-row-control", null, o.control) : h("span"),
            o.below ? h("div.sm-kit-row-below", null, o.below) : null);
    }

    function tile(name) {
        return h("span.sm-kit-tile", { "aria-hidden": "true" }, icon(name));
    }

    function badge(value) {
        return h("span.sm-kit-badge", null, typeof value === "number" ? window.ScimapDom.n(value) : String(value));
    }

    /** A small "?" that explains, on hover or focus. */
    function tip(label, text) {
        return h("span.sm-kit-tip", { tabindex: "0", role: "img", "aria-label": label + ": " + text, "data-tooltip": text }, "?");
    }

    /** ok, warn, todo or muted; an optional icon before the text. */
    function pill(kind, text, iconName) {
        return h("span.sm-kit-pill.is-" + kind, null, iconName ? icon(iconName, "xs") : null, h("span", null, text));
    }

    /** A checkbox: on, off or mixed (some of a list). */
    function checkbox(options) {
        const o = options || {};
        let state = o.mixed ? "mixed" : Boolean(o.checked);
        const node = h("button.sm-kit-check", { type: "button", role: "checkbox", "aria-label": o.label || null,
            tabindex: o.tabindex, disabled: o.disabled || null,
            html: '<svg viewBox="0 0 16 16" aria-hidden="true"><path class="sm-kit-check-tick" d="M4.2 8.3 6.9 11 11.9 5.6"/><path class="sm-kit-check-dash" d="M4.5 8h7"/></svg>',
            onclick: (e) => {
                if (o.passive) return;
                e.stopPropagation();
                set(state !== true);
                if (o.onChange) o.onChange(state === true, e);
            } });
        function set(v) {
            state = v;
            node.setAttribute("aria-checked", v === "mixed" ? "mixed" : String(Boolean(v)));
            node.classList.toggle("is-on", v === true);
            node.classList.toggle("is-mixed", v === "mixed");
        }
        set(state);
        return { node, set };
    }

    /**
     * A dropdown that shows its value and opens a searchable list.
     *   items  [{value, label, hint}]; value "" is the empty choice
     *   empty  what shows when nothing is chosen
     * The node is also a drop target when `drop` names one (data-drop).
     */
    function select(options) {
        const o = options || {};
        let value = o.value === undefined || o.value === null ? "" : o.value;
        const text = h("span.sm-kit-select-text");
        const node = h("button.sm-kit-select" + (o.mono ? ".is-mono" : ""), { type: "button", "aria-haspopup": "listbox",
            "aria-expanded": "false", "aria-label": o.label || null, "data-drop": o.drop || null,
            onclick: () => open() }, o.icon ? icon(o.icon, "sm") : null, text, h("span.sm-kit-select-chev", null, icon("chevD", "xs")));
        function paint() {
            const item = (o.items || []).find((it) => it.value === value);
            text.textContent = value === "" ? (o.empty || "Choose…") : (item ? item.label : value);
            node.classList.toggle("is-empty", value === "");
        }
        function open() {
            const ui = window.ScimapUi;
            if (!ui) return;
            ui.pickList(node, {
                title: o.title || o.label || "", noun: o.noun || "values", items: o.items || [], value,
                onChange: (v) => { set(v); if (o.onChange) o.onChange(v); },
            });
        }
        function set(v) {
            value = v === undefined || v === null ? "" : v;
            paint();
        }
        set(value);
        return { node, set, get value() { return value; } };
    }

    /**
     * A section that folds. The body is built when it opens and its height
     * slides; the same press folds it again.
     */
    function fold(options) {
        const o = options || {};
        let open = Boolean(o.open);
        const body = h("div.sm-kit-fold-body");
        const head = h("button.sm-kit-fold-head", { type: "button", "aria-expanded": String(open), onclick: () => toggle() },
            h("span.sm-kit-fold-chev", null, icon("chevR", "xs")),
            h("span.sm-kit-fold-label", null, o.label),
            o.hint ? h("span.sm-kit-fold-hint", null, o.hint) : null);
        const node = h("div.sm-kit-fold" + (open ? ".is-open" : ""), o.attrs || null, head, body);
        function fill() {
            body.innerHTML = "";
            if (open) body.append(o.content());
        }
        function toggle(force) {
            const next = force === undefined ? !open : Boolean(force);
            if (next === open) return;
            const from = body.getBoundingClientRect().height;
            open = next;
            node.classList.toggle("is-open", open);
            head.setAttribute("aria-expanded", String(open));
            if (open) fill();
            if (!reduced()) {
                const to = open ? body.scrollHeight : 0;
                body.style.height = from + "px";
                body.style.overflow = "hidden";
                void body.offsetHeight;
                body.style.transition = "height 200ms cubic-bezier(0.2, 0, 0, 1), opacity 200ms cubic-bezier(0.2, 0, 0, 1)";
                body.style.height = to + "px";
                body.style.opacity = open ? "1" : "0";
                setTimeout(() => {
                    body.style.height = "";
                    body.style.overflow = "";
                    body.style.transition = "";
                    body.style.opacity = "";
                    if (!open) body.innerHTML = "";
                }, 220);
            } else if (!open) body.innerHTML = "";
            if (o.onToggle) o.onToggle(open);
        }
        fill();
        return { node, toggle, get open() { return open; } };
    }

    /**
     * A path as its file name with a short folder under it; the whole path
     * is in the tooltip, and a press on the folder shows it in full.
     */
    function path(full, options) {
        const o = options || {};
        const clean = String(full || "").replace(/[\\/]+$/, "");
        const parts = clean.split(/[\\/]/);
        const name = o.folder ? "" : parts.pop();
        const dir = parts.join("/");
        const short = shortDir(dir);
        const where = h("button.sm-kit-path-dir", { type: "button", "data-tooltip": tildePath(dir) + (o.folder ? "" : "/"),
            "aria-label": "Show the full path", onclick: () => {
                const long = node.classList.toggle("is-full");
                where.textContent = long ? tildePath(dir) + "/" : short;
            } }, short);
        const node = h("span.sm-kit-path", null, name ? h("span.sm-kit-path-name", null, name) : null, where);
        return node;
    }

    /** The last two folders of a path, "…/" before them when there are more. */
    function shortDir(dir) {
        const t = tildePath(dir);
        const parts = t.split("/").filter(Boolean);
        if (parts.length <= 3) return t + "/";
        return "…/" + parts.slice(-2).join("/") + "/";
    }

    /** A text field in the notebook's style, with an optional icon. */
    function input(options) {
        const o = options || {};
        const field = h("input", { type: o.type || "text", value: o.value || "", placeholder: o.placeholder || "",
            "aria-label": o.label || null, spellcheck: "false", autocomplete: "off" });
        const clear = o.clearable ? h("button.sm-kit-input-x", { type: "button", "aria-label": "Clear", hidden: !o.value || null,
            onclick: () => { field.value = ""; clear.hidden = true; field.dispatchEvent(new Event("input")); field.dispatchEvent(new Event("change")); field.focus(); } },
        icon("x", "xs")) : null;
        if (clear) field.addEventListener("input", () => { clear.hidden = !field.value; });
        const node = h("label.sm-kit-input" + (o.mono ? ".is-mono" : "") + (o.className ? "." + o.className : ""), null,
            o.icon ? icon(o.icon, "xs") : null, field, clear);
        return { node, input: field };
    }

    // C1 (UX-03): one word per step state for the step, the plot sidebar, the
    // guided list and history, with the one action that moves it on. The same
    // table as server/lexicon.py STATES (a test keeps them equal).
    const STATES = {
        done: { word: "Done", action: null },
        running: { word: "Running", action: "Stop" },
        queued: { word: "Queued", action: "Stop" },
        failed: { word: "Failed", action: "Retry" },
        outdated: { word: "Out of date", action: "Run again" },
        needs_fixing: { word: "Needs fixing", action: "Fix the input" },
        cancelled: { word: "Cancelled", action: "Run" },
        idle: { word: "Not run", action: "Run" },
    };
    // C1 (UX-14): every jump from a result to the tissue says this.
    const VIEW_IN_TISSUE = "View in tissue";

    /** The state key a step shows: an out-of-date step whose input is gone needs fixing. */
    function stateOf(state, cell) {
        if (state === "outdated" && cell && cell.stale && cell.stale.derived === "needs_fixing") return "needs_fixing";
        return STATES[state] ? state : "idle";
    }

    function stateWord(state, cell) {
        return STATES[stateOf(state, cell)].word;
    }

    return { card, row, tile, badge, tip, pill, checkbox, select, fold, path, shortDir, input,
        STATES, VIEW_IN_TISSUE, stateOf, stateWord };
})();

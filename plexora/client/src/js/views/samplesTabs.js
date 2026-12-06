/**
 * samplesTabs.js -- the Samples page's tabs, drawn in place.
 *
 * The page lists projects; a plugin can add a tab beside them (a NavItem on the
 * "open_project" menu). One that declares a `panel` is drawn inside this page
 * rather than on a page of its own: the first time its tab opens, the plugin's
 * scripts and styles -- handed over as data by the server, never named here --
 * are loaded with the tool loader's own functions, and the plugin's script,
 * having registered `window.PlexoraSamplesTabs[panel] = {mount(host)}`, draws
 * into the empty panel. Core calls none of the plugin's routes; the plugin's
 * code does its own talking.
 *
 * The open tab is kept in the address (`?tab=`), so a reload, a link and Back
 * land on it. The Projects list underneath is hidden, never torn down, so
 * coming back to it is instant and keeps its search and scroll.
 *
 * Every tab looks the same from the outside (owner, 2026-12-05): its own line
 * under "Samples" and its own buttons where Projects keeps Import, so the
 * header never changes height, and the line Projects keeps its breadcrumb on.
 * `mount(host, {subtitle, actions, crumb})` hands the plugin those elements;
 * core empties them on the way out. Switching
 * slides the underline to the tab and fades the panel in.
 */
(function () {
    "use strict";

    /**
     * The Samples toolbar, the same on every tab (owner, 2026-12-05): Select all,
     * the search, the locations, the sort and the grid/list switch, in Projects'
     * own markup and classes, and Projects' selection bar under it. Which of them
     * a tab shows is the tab's to say -- `ctx.toolbar(config)`:
     *
     *   select:    {onAll(on)} -- with `bulk`, the selection bar's actions
     *              ([{label, icon, danger, onClick}])
     *   search:    {placeholder, onInput(query)}
     *   locations: {options: [{value, label}], onChange(value)} (shown from two)
     *   sort:      {options: [{value, label}], onChange(value)}
     *   view:      {onChange("grid" | "list")}
     *   extras:    nodes of the tab's own (a filter chip), after the search
     *
     * The sort and the view are kept per tab (`api.sort`, `api.view` say what
     * to start from). `api.setSelection(count, total)` paints Select all and the
     * bar; `api.setLocations(options)` refills the locations.
     */
    function makeToolbar(panel, bar, selectionBar, config) {
        const c = config || {};
        const key = "plexora.samplesTab." + panel;
        let kept = {};
        try { kept = JSON.parse(window.localStorage.getItem(key) || "{}") || {}; } catch (error) { kept = {}; }
        const keep = (patch) => {
            kept = Object.assign(kept, patch);
            try { window.localStorage.setItem(key, JSON.stringify(kept)); } catch (error) { /* a preference */ }
        };
        const el = (tag, cls, attrs) => {
            const node = document.createElement(tag);
            if (cls) node.className = cls;
            Object.entries(attrs || {}).forEach(([k, v]) => { if (v !== null && v !== undefined) node.setAttribute(k, v); });
            return node;
        };
        const icon = (name) => el("span", "fas fa-" + name, { "aria-hidden": "true" });
        bar.replaceChildren();
        selectionBar.replaceChildren();
        const api = { sort: null, view: kept.view === "list" ? "list" : "grid", setSelection() {}, setLocations() {} };

        if (c.select) {
            const all = el("button", "open-project-select-all", { type: "button", role: "checkbox", "aria-checked": "false",
                title: "Select every item shown" });
            const box = el("span", "open-project-select-box", { "aria-hidden": "true" });
            box.append(icon("check"), icon("minus"));
            all.append(box, document.createTextNode(" Select all"));
            all.addEventListener("click", () => c.select.onAll(all.getAttribute("aria-checked") !== "true"));
            bar.append(all);
            const count = el("span", "project-selection-count");
            const actions = el("div", "project-selection-actions");
            (c.bulk || []).forEach((action) => {
                const b = el("button", "btn btn-sm " + (action.danger ? "btn-outline-danger" : "btn-outline-light"), { type: "button" });
                if (action.icon) b.append(icon(action.icon), document.createTextNode(" "));
                b.append(document.createTextNode(action.label));
                b.addEventListener("click", () => action.onClick());
                actions.append(b);
            });
            const clear = el("button", "btn btn-sm btn-link", { type: "button" });
            clear.textContent = "Clear";
            clear.addEventListener("click", () => c.select.onAll(false));
            actions.append(clear);
            selectionBar.append(count, actions);
            api.setSelection = (n, total) => {
                all.hidden = !total;
                all.setAttribute("aria-checked", n && n >= total ? "true" : n ? "mixed" : "false");
                selectionBar.hidden = !n;
                count.textContent = n === 1 ? "1 selected" : n + " selected";
            };
            api.setSelection(0, 0);
        }
        if (c.search) {
            const wrap = el("div", "open-project-search");
            const input = el("input", "", { type: "text", placeholder: c.search.placeholder || "Search…", autocomplete: "off",
                "aria-label": c.search.placeholder || "Search" });
            wrap.append(icon("magnifying-glass"), input);
            input.addEventListener("input", () => c.search.onInput(input.value));
            bar.append(wrap);
        }
        (c.extras || []).forEach((node) => { if (node) bar.append(node); });
        if (c.locations) {
            const select = el("select", "open-project-sort open-project-location", { "aria-label": "Location",
                title: "Show the items kept in one place" });
            select.addEventListener("change", () => c.locations.onChange(select.value));
            api.setLocations = (options) => {
                const now = select.value;
                select.replaceChildren();
                const any = el("option", "", { value: "" });
                any.textContent = "All locations";
                select.append(any);
                (options || []).forEach((o) => {
                    const opt = el("option", "", { value: o.value });
                    opt.textContent = o.label;
                    select.append(opt);
                });
                select.value = (options || []).some((o) => o.value === now) ? now : "";
                select.hidden = (options || []).length < 2;
            };
            api.setLocations(c.locations.options || []);
            bar.append(select);
        }
        if (c.sort && (c.sort.options || []).length) {
            const select = el("select", "open-project-sort", { "aria-label": "Sort" });
            c.sort.options.forEach((o) => {
                const opt = el("option", "", { value: o.value });
                opt.textContent = o.label;
                select.append(opt);
            });
            const start = c.sort.options.some((o) => o.value === kept.sort) ? kept.sort : c.sort.options[0].value;
            select.value = start;
            api.sort = start;
            select.addEventListener("change", () => { keep({ sort: select.value }); c.sort.onChange(select.value); });
            bar.append(select);
        }
        if (c.view) {
            const group = el("div", "open-project-view-toggle", { role: "group", "aria-label": "View" });
            const grid = el("button", "view-toggle-button", { type: "button", title: "Grid view" });
            const list = el("button", "view-toggle-button", { type: "button", title: "List view" });
            grid.append(icon("grip"));
            list.append(icon("list"));
            const paint = () => {
                grid.classList.toggle("is-active", api.view === "grid");
                list.classList.toggle("is-active", api.view === "list");
            };
            const set = (view) => { api.view = view; keep({ view }); paint(); c.view.onChange(view); };
            grid.addEventListener("click", () => set("grid"));
            list.addEventListener("click", () => set("list"));
            group.append(grid, list);
            paint();
            bar.append(group);
        }
        bar.hidden = !bar.childElementCount;
        return api;
    }

    function boot() {
        const strip = document.querySelector(".open-project-tabs[data-samples-tabs]");
        const host = document.getElementById("open-project-panel");
        const main = document.getElementById("open-project-main");
        if (!strip || !host || !main) return undefined;
        const projectsOnly = [document.getElementById("project-count"),
            document.getElementById("open-project-actions")].filter(Boolean);
        const tabSubtitle = document.getElementById("open-project-tab-subtitle");
        const tabActions = document.getElementById("open-project-tab-actions");
        const reduced = () => window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        // One underline that slides to the open tab (the tabs' own borders are its fallback).
        const ink = document.createElement("span");
        ink.className = "open-project-tab-ink";
        ink.setAttribute("aria-hidden", "true");
        strip.append(ink);
        strip.classList.add("has-ink");
        const moveInk = (instant) => {
            const on = strip.querySelector(".open-project-tab.is-active");
            if (!on) { ink.style.opacity = "0"; return; }
            if (instant || reduced()) ink.classList.add("is-instant");
            ink.style.opacity = "1";
            ink.style.width = on.offsetWidth + "px";
            // The strip is the tabs' offset parent (position: relative), so a tab's offsetLeft is its place in it.
            ink.style.transform = "translateX(" + on.offsetLeft + "px)";
            if (instant || reduced()) requestAnimationFrame(() => ink.classList.remove("is-instant"));
        };
        const enter = (node) => {
            if (!node || reduced()) return;
            node.classList.remove("is-entering");
            void node.offsetWidth;  // restart the animation
            node.classList.add("is-entering");
            // Gone once it has played: a transform held on the panel would make it the frame of every
            // fixed dialog a tab opens inside it.
            node.addEventListener("animationend", () => node.classList.remove("is-entering"), { once: true });
        };
        const loader = window.PlexoraToolLoader;
        let current = "";
        let cleanup = null;
        let seq = 0;

        function tabOf(panel) {
            return Array.from(strip.querySelectorAll(".open-project-tab[data-panel]"))
                .find((tab) => tab.dataset.panel === panel) || null;
        }

        function mark(panel) {
            strip.querySelectorAll(".open-project-tab").forEach((tab) => {
                const on = (tab.dataset.panel || "") === panel && tab.hasAttribute("data-panel");
                tab.classList.toggle("is-active", on);
                tab.setAttribute("aria-selected", String(on));
            });
        }

        function remember(panel, push) {
            try {
                const url = new URL(window.location.href);
                if (panel) url.searchParams.set("tab", panel);
                else url.searchParams.delete("tab");
                if (url.href === window.location.href) return;
                if (push) window.history.pushState({ samplesTab: panel }, "", url.href);
                else window.history.replaceState({ samplesTab: panel }, "", url.href);
            } catch (error) {
                /* An address that cannot be rewritten: the tab still opens. */
            }
        }

        function stand() {
            if (cleanup) {
                try { cleanup(); } catch (error) { console.error("Plexora: a Samples tab failed to close", error); }
            }
            cleanup = null;
            host.replaceChildren();
            if (tabSubtitle) tabSubtitle.replaceChildren();
            if (tabActions) tabActions.replaceChildren();
        }

        function say(text) {
            const p = document.createElement("p");
            p.className = "open-project-panel-note";
            p.textContent = text;
            host.replaceChildren(p);
        }

        async function show(panel, push) {
            const tab = panel ? tabOf(panel) : null;
            if (panel && !tab) panel = "";
            if (panel === current && (panel ? host.childElementCount : true)) return;
            const mine = ++seq;
            const first = current === "" && !push && !host.childElementCount && main.dataset.shown !== "1";
            current = panel;
            mark(panel);
            moveInk(first);
            remember(panel, push);
            stand();
            const projects = !panel;
            main.hidden = !projects;
            main.dataset.shown = "1";
            host.hidden = projects;
            projectsOnly.forEach((node) => { node.hidden = !projects; });
            if (tabSubtitle) { tabSubtitle.hidden = projects; tabSubtitle.textContent = projects ? "" : "Loading…"; }
            if (tabActions) tabActions.hidden = projects;
            if (projects) { enter(main); return; }
            say("Loading…");
            enter(host);
            let assets = null;
            try { assets = JSON.parse(tab.dataset.assets || "null"); } catch (error) { assets = null; }
            try {
                if (assets && loader && loader.loadScripts) {
                    await Promise.all((assets.styles || []).map((href) => loader.loadStyle(href)));
                    await loader.loadScripts(assets.scripts || []);
                }
            } catch (error) {
                if (mine === seq) say("This tab could not be loaded. Reload the page to try again.");
                return;
            }
            if (mine !== seq) return;
            const entry = (window.PlexoraSamplesTabs || {})[panel];
            if (!entry || typeof entry.mount !== "function") {
                say("This tab could not be drawn.");
                return;
            }
            host.replaceChildren();
            // The line Projects has its breadcrumb on ("All projects"), on every tab, so the toolbar and the
            // cards below start at the same height whichever tab is open.
            const crumbs = document.createElement("nav");
            crumbs.className = "open-project-crumbs";
            crumbs.setAttribute("aria-label", "Location");
            const crumb = document.createElement("span");
            crumb.className = "open-project-crumb is-current";
            crumb.textContent = "All " + tab.textContent.trim().toLowerCase();
            crumbs.append(crumb);
            const bar = document.createElement("div");
            bar.className = "open-project-toolbar";
            bar.hidden = true;
            const selectionBar = document.createElement("div");
            selectionBar.className = "project-selection-bar";
            selectionBar.hidden = true;
            const body = document.createElement("div");
            body.className = "open-project-panel-body";
            host.append(crumbs, bar, selectionBar, body);
            if (tabSubtitle) tabSubtitle.textContent = "";
            enter(host);
            try {
                // `crumb`: the tab may name its own ("All notebooks" for "Single-cell analysis").
                // `toolbar(config)`: the Samples toolbar, the tab saying which controls it has (makeToolbar).
                const out = entry.mount(body, { subtitle: tabSubtitle, actions: tabActions, crumb,
                    toolbar: (config) => makeToolbar(panel, bar, selectionBar, config) });
                cleanup = typeof out === "function" ? out : null;
            } catch (error) {
                console.error("Plexora: a Samples tab failed to draw", error);
                say("This tab could not be drawn.");
            }
        }

        const onClick = (event) => {
            const tab = event.target.closest(".open-project-tab[data-panel]");
            if (!tab || !strip.contains(tab)) return;
            if (event.metaKey || event.ctrlKey || event.shiftKey || event.button === 1) return;  // a new tab of its own
            event.preventDefault();
            show(tab.dataset.panel || "", true);
        };
        const onPop = () => {
            let want = "";
            try { want = new URLSearchParams(window.location.search).get("tab") || ""; } catch (error) { want = ""; }
            show(want, false);
        };
        // The count line fades in each time its words change (a tab's count arriving, a search narrowing it).
        const fresh = (node) => {
            if (!node || typeof MutationObserver !== "function") return null;
            let last = node.textContent;
            const watch = new MutationObserver(() => {
                if (node.textContent === last || reduced()) return;
                last = node.textContent;
                node.classList.remove("is-fresh");
                void node.offsetWidth;
                node.classList.add("is-fresh");
            });
            watch.observe(node, { childList: true, characterData: true, subtree: true });
            return watch;
        };
        const freshWatches = [fresh(tabSubtitle), fresh(document.getElementById("project-count"))].filter(Boolean);
        const onResize = () => moveInk(true);
        strip.addEventListener("click", onClick);
        window.addEventListener("popstate", onPop);
        window.addEventListener("resize", onResize);
        onPop();
        moveInk(true);
        return () => {
            strip.removeEventListener("click", onClick);
            window.removeEventListener("popstate", onPop);
            window.removeEventListener("resize", onResize);
            freshWatches.forEach((w) => w.disconnect());
            ink.remove();
            strip.classList.remove("has-ink");
            stand();
        };
    }

    if (typeof window !== "undefined" && window.PlexoraPage) window.PlexoraPage.register(boot);
})();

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
            const body = document.createElement("div");
            body.className = "open-project-panel-body";
            host.append(crumbs, body);
            if (tabSubtitle) tabSubtitle.textContent = "";
            enter(host);
            try {
                // `crumb`: the tab may name its own ("All notebooks" for "Single-cell analysis").
                const out = entry.mount(body, { subtitle: tabSubtitle, actions: tabActions, crumb });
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
            ink.remove();
            strip.classList.remove("has-ink");
            stand();
        };
    }

    if (typeof window !== "undefined" && window.PlexoraPage) window.PlexoraPage.register(boot);
})();

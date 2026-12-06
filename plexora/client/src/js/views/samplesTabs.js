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
 */
(function () {
    "use strict";

    function boot() {
        const strip = document.querySelector(".open-project-tabs[data-samples-tabs]");
        const host = document.getElementById("open-project-panel");
        const main = document.getElementById("open-project-main");
        if (!strip || !host || !main) return undefined;
        const projectsOnly = [document.getElementById("project-count"),
            document.querySelector(".open-project-header-actions")].filter(Boolean);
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
            current = panel;
            mark(panel);
            remember(panel, push);
            stand();
            const projects = !panel;
            main.hidden = !projects;
            host.hidden = projects;
            projectsOnly.forEach((node) => { node.hidden = !projects; });
            if (projects) return;
            say("Loading…");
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
            try {
                const out = entry.mount(host);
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
        strip.addEventListener("click", onClick);
        window.addEventListener("popstate", onPop);
        onPop();
        return () => {
            strip.removeEventListener("click", onClick);
            window.removeEventListener("popstate", onPop);
            stand();
        };
    }

    if (typeof window !== "undefined" && window.PlexoraPage) window.PlexoraPage.register(boot);
})();

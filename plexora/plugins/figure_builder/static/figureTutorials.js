/**
 * figureTutorials.js - what Guided Tutorials needs from Figure Builder.
 *
 * The walkthrough itself is data (../tutorials/figures.yaml). This file gives
 * the tutorial engine (core's services/guide.js and services/tutorials.js)
 * the parts only this plugin can know:
 *
 *   hosts    the plugin's own pages a step can be on: the figure canvas
 *            (`figure_builder.workspace`) and the Figures / Captures pages
 *            (`figure_builder.library`), each active while its root is on the
 *            page. The viewer is core's host.
 *   routes   how to get to those pages from anywhere else: from the viewer
 *            with the dock open, the dock's own way to the canvas (it asks
 *            which figure); otherwise the Figures page.
 *   anchors  inspector sections the canvas builds in script, which a
 *            template attribute cannot reach (`target: {anchor: ...}`).
 *   facts    "a view is on the page" -- true however it got there.
 *
 * Loaded on the viewer (Plugin.viewer_scripts, so the route exists before the
 * tool is ever opened) and on the plugin's pages (Plugin.scripts). Run twice
 * when both lists put it on one page, so it registers once.
 *
 * Classic script, no globals beyond the guard.
 */
(function (global) {
    "use strict";

    if (global.__figureBuilderTutorials) return;
    global.__figureBuilderTutorials = true;

    const doc = () => global.document;

    function url(path) {
        return typeof global.plexoraUrl === "function" ? global.plexoraUrl(path) : `/${path}`;
    }

    function shown(node) {
        if (!node || !node.getBoundingClientRect) return false;
        const box = node.getBoundingClientRect();
        return box.width > 0 && box.height > 0;
    }

    /** The first match that is on screen: the inspector keeps hidden copies of
     *  some sections (one per object kind) in the page at once. */
    function firstShown(selector) {
        return Array.from(doc().querySelectorAll(selector)).find(shown) || null;
    }

    function navBottom() {
        const nav = doc().getElementById("topBar");
        return nav ? Math.max(0, nav.getBoundingClientRect().bottom) : 0;
    }

    const onCanvas = () => Boolean(doc().getElementById("fb_workspace"));
    const onLibrary = () => Boolean(doc().querySelector(".fb-library"));

    /** The live viewer controller, when the dock is open on this page. */
    function dockController() {
        try {
            return global.__plexora.plugins.get("figure_builder").sidebarController || null;
        } catch (error) {
            return null;
        }
    }

    function go(guide, href) {
        if (guide && typeof guide.flush === "function") guide.flush();
        const router = global.PlexoraRouter;
        if (router && typeof router.canRoute === "function" && router.canRoute(href)) router.go(href);
        else global.location.href = href;
    }

    function host(guide, active) {
        return {
            active,
            mount: () => doc().body,
            root: () => doc().body,
            // Above the canvas's own floating bars and menus (9000+ are its
            // dialogs' and toasts', which the card keeps clear of instead).
            z: 1150,
            insets: () => ({ top: navBottom(), right: 0, bottom: 0, left: 0 }),
            obstacles: () => Array.from(doc().querySelectorAll(
                ".fb-menu, .fb-context-bar, .fb-context-popover, .fb-toast, .plx-menu, .dropdown-menu.show"))
                .filter((node) => shown(node) && !(guide.owns && guide.owns(node))),
            pillMount: () => null,
            reveal: (target, ctx) => {
                const tutorials = global.PlexoraTutorials;
                return tutorials && typeof tutorials.runReveal === "function"
                    ? tutorials.runReveal(ctx && ctx.step && ctx.step.reveal) : null;
            },
        };
    }

    function register(guide) {
        guide.host("figure_builder.workspace", host(guide, onCanvas));
        guide.host("figure_builder.library", host(guide, () => !onCanvas() && onLibrary()));

        guide.route("figure_builder.workspace", () => {
            if (onLibrary()) {
                // Already at the door: which figure is the user's choice.
                return { text: "This part is on the Figure Canvas. Open a figure from this list, "
                    + "or start one with New Figure.", label: "" };
            }
            const dock = dockController();
            if (dock && typeof dock.goToCanvas === "function") {
                return { text: "This part is on the Figure Canvas. Choose a figure to open, or a new one.",
                         label: "Open Figure Canvas", go: () => dock.goToCanvas() };
            }
            return { text: "This part is on the Figure Canvas: open a figure from your Figures.",
                     label: "Open Figures", go: () => go(guide, url("plugins/figure_builder/figures")) };
        });
        guide.route("figure_builder.library", () => ({
            text: "This part is on the Figures page.", label: "Open Figures",
            go: () => go(guide, url("plugins/figure_builder/figures")),
        }));

        guide.anchors("*", {
            // One image selected: the inspector's Scale bar section; several:
            // the shared one (figureImagePanel.js ioScalebar / ioMultiBars).
            "figure_builder.scalebar": () => firstShown("#fb_right .fb-io-bar, #fb_right .fb-io-mbars"),
            "figure_builder.labels": () => firstShown("#fb_right .fb-io-labels, #fb_right .fb-io-mlabels"),
            "figure_builder.page": "#fb_page",
        });
    }

    function registerFacts() {
        const tutorials = global.PlexoraTutorials;
        if (!tutorials || typeof tutorials.fact !== "function" || registerFacts.done) return;
        registerFacts.done = true;
        // A view on the figure's page, by any route: dragged from Assets,
        // added as a layout, or dropped from the Captures dialog.
        tutorials.fact("figure_builder.placed", () => onCanvas()
            && Boolean(doc().querySelector("#fb_page_surface .fb-panel")));
    }

    registerFacts();
    (global.PlexoraGuideReady = global.PlexoraGuideReady || []).push((guide) => {
        registerFacts();
        register(guide);
    });
})(typeof window !== "undefined" ? window : globalThis);

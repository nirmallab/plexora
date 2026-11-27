/**
 * The page's side of the Plexora desktop app.
 *
 * `window.PlexoraDesktop` is an object inside the app's window and `null`
 * everywhere else -- a browser tab, a notebook iframe, a browser tab of the
 * very server the app started ("Open in Browser"). Every caller feature-tests
 * it, so the same page works in all of them and the browser keeps exactly the
 * behaviour it had before the app existed.
 *
 * Loaded in <head>, before anything else that could ask, and never swapped
 * out by the app router: the shell's event subscriptions below live for the
 * whole page and have to survive a route change.
 *
 * What the shell provides is in desktop/src-tauri/src/commands.rs; this file
 * is only the translation. Nothing here reads a token -- the page is already
 * authenticated by the cookie its first request set.
 */
(function () {
    "use strict";

    const tauri = window.__TAURI__;
    const shell = window.__PLEXORA_DESKTOP__;
    if (!tauri || !tauri.core || typeof tauri.core.invoke !== "function" || !shell) {
        window.PlexoraDesktop = null;
        return;
    }

    const invoke = tauri.core.invoke;
    const listen = tauri.event && tauri.event.listen;
    document.documentElement.classList.add("is-desktop");

    function base() {
        return window.PLEXORA_BASE_URL || "";
    }

    function toast(options) {
        if (window.PlexoraToast) window.PlexoraToast.show(options);
    }

    // -- files ---------------------------------------------------------------

    /**
     * A native Open dialog, parented to this window.
     * @param mode "file" | "directory"
     * @param filter one of native_dialog.py's filter names ("image", "csv",
     *   "h5ad", "data", "channels", "any")
     * @returns the chosen paths, or [] if cancelled.
     */
    function pickPaths({mode = "file", multiple = false, filter = "any",
                        title = null, defaultPath = null} = {}) {
        return invoke("pick_paths", {
            mode: mode === "directory" ? "directory" : "file",
            multiple: Boolean(multiple),
            filter: filter || "any",
            title: title || null,
            defaultPath: defaultPath || null,
        });
    }

    /**
     * A native Save dialog that only ASKS: the chosen path, or null when the
     * user cancelled. For a file the server is about to write (an exported
     * project), so it is written once, straight there -- never staged and
     * copied the way `saveBlob` and the download handler must.
     */
    function pickSavePath({name = null, title = null, defaultPath = null} = {}) {
        return invoke("pick_save_path", {
            name: name || null,
            title: title || null,
            defaultPath: defaultPath || null,
        });
    }

    /** Say where a file went, with the way to it. */
    function announceSaved(path, name) {
        toast({
            title: `Saved ${name || basename(path)}`,
            note: path,
            timeout: 8000,
            actions: [{label: shell.platform === "macos" ? "Show in Finder" : "Show in folder",
                       onSelect: () => { invoke("reveal_path", {path}).catch(() => {}); }}],
        });
    }

    /**
     * Save a Blob through a native Save dialog. Resolves the path, or null
     * when the user cancelled. A WebView cannot save a Blob by itself (a
     * `download` link does nothing in WKWebView), so every in-page export in
     * the app comes through here.
     */
    async function saveBlob(blob, filename, {announce = true} = {}) {
        const bytes = new Uint8Array(await blob.arrayBuffer());
        const name = filename || "download";
        const path = await invoke("save_bytes", bytes, {
            headers: {"x-plexora-name": encodeURIComponent(name)},
        });
        if (path && announce) announceSaved(path, name);
        return path;
    }

    /** The bytes of a local file the user dropped. */
    async function readFile(path) {
        const result = await invoke("read_file", {path});
        return result instanceof ArrayBuffer ? new Uint8Array(result) : new Uint8Array(result || []);
    }

    function basename(path) {
        return String(path).split(/[\\/]/).filter(Boolean).pop() || "file";
    }

    const MIME = {png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", gif: "image/gif",
                  webp: "image/webp", svg: "image/svg+xml", tif: "image/tiff", tiff: "image/tiff"};

    /** A dropped path as a `File`, for code written against the DOM's. */
    async function fileFromPath(path) {
        const name = basename(path);
        const ext = name.includes(".") ? name.split(".").pop().toLowerCase() : "";
        return new File([await readFile(path)], name, {type: MIME[ext] || ""});
    }

    // -- the app -------------------------------------------------------------

    function openInBrowser(path) {
        const here = path || (window.location.pathname + window.location.search);
        return invoke("open_in_browser", {path: here});
    }

    /**
     * View > Reload: the browser's reload button, which the window has no
     * toolbar for, and what to reach for when the page has got stuck.
     *
     * The page reloads itself rather than asking the shell, so the row works
     * whatever version of the shell is around it. It is as good as a hard
     * refresh for Plexora's own code: everything under /client/ is served
     * `Cache-Control: no-cache` (Werkzeug's send_file default), so every
     * script and stylesheet is checked against the server on every load.
     */
    function reload() {
        window.location.reload();
    }

    const api = {
        version: shell.version,
        platform: shell.platform,
        arch: shell.arch,
        webview: shell.webview,
        serverOrigin: shell.serverOrigin,

        /** The shell's dialogs pick one kind at a time on every platform. */
        browseCapability: () => "kinds",
        pickPaths,
        pickSavePath,
        saveBlob,
        readFile,
        fileFromPath,
        revealPath: (path) => invoke("reveal_path", {path}),
        openInBrowser,
        reload,
        openUrl: (url) => invoke("open_url", {url}),
        quit: () => invoke("quit_app"),
        newWindow: () => invoke("new_window"),
        serverInfo: () => invoke("server_info"),
        takePendingOpens: () => invoke("take_pending_opens"),
        toggleFullscreen: () => invoke("toggle_fullscreen"),
        isFullscreen: () => invoke("is_fullscreen"),
        /** A navbar row only the shell can carry out: "show_data",
         *  "show_logs", "zoom_in", "zoom_out", "zoom_reset" (commands.rs
         *  SHELL_ACTIONS). */
        shellAction: (id) => invoke("shell_action", {id}),
        notify: (title, body) => invoke("notify", {title, body: body || null}),
        /** Help > Check for Updates, from the signed release manifest the
         *  shell's updater reads: {current, latest, available, notes, date,
         *  kind: "inplace" | "deb" | "none", url}. */
        checkUpdate: () => invoke("check_update"),
        /** Download, verify and install the update the last check found, then
         *  relaunch. Resolves only if the relaunch did not happen; rejects
         *  with the reason when the install failed and the server is back. */
        installUpdate: () => invoke("install_update"),
        /** `fn({phase, downloaded, total})` while installUpdate runs.
         *  Returns a function that stops listening. */
        onUpdateProgress: (fn) => {
            if (typeof listen !== "function") return () => {};
            const pending = listen("plexora://update-progress", (event) => fn(event.payload || {}));
            return () => { pending.then((stop) => stop()).catch(() => {}); };
        },
        /** A notification only when the user is not looking at this window:
         *  a finished export they are watching needs no second announcement. */
        notifyIfAway({title, body} = {}) {
            if (!title) return Promise.resolve(false);
            if (!document.hidden && document.hasFocus()) return Promise.resolve(false);
            return invoke("notify", {title, body: body || null}).then(() => true, () => false);
        },
        async copyImagePng(blob) {
            return invoke("copy_image", new Uint8Array(await blob.arrayBuffer()));
        },
        /** Where the page reads a granted file: the shell's `plexora-file`
         *  scheme as this WebView serves it (desktop/src-tauri/src/
         *  localfiles.rs), or null for a shell without it. */
        localFiles: typeof shell.localFiles === "string" ? shell.localFiles : null,
        /** Browser rendering (Settings > Advanced): let this page read
         *  project `datasource`'s own image and mask through `localFiles`.
         *  The shell asks the server which files that project reads -- the
         *  page names a project, never a path -- and resolves
         *  [{kind: "image"|"labels", path, url, size, error}]; it rejects
         *  when the setting is off. */
        grantLocalFiles: (datasource) => invoke("grant_local_files", {datasource: String(datasource || "")}),
    };

    // -- menus -------------------------------------------------------------------
    //
    // A native menu item for something the page already does clicks the same
    // element the page's own shortcut clicks, so the two can never disagree.

    const MENU_TARGETS = {
        "page:import": "#sample-import-menu",
        "page:open": 'a[data-shortcut="mod+o"]',
        "page:settings": "#nav_settings",
        "page:export_png": "#nav_export_image_png",
        "page:export_pdf": "#nav_export_image_pdf",
        // A project as one `.plexora` file (views/projectImport.js and
        // projectExport.js bind these rows). Export needs a sample on screen;
        // on the Samples page, the page claims it for its selection first.
        "page:import_project": "#nav_import_project",
        "page:export_project": "#nav_export_project",
        "page:scalebar": "#nav_toggle_scalebar",
        "page:check_updates": "#nav_check_updates",
        "page:tutorials": "#nav_tutorials",
        "page:shortcuts": "#nav_shortcuts",
        "page:report_issue": "#nav_report_issue",
        "page:request_feature": "#nav_request_feature",
        "page:docs": "#nav_docs",
    };

    function menuTarget(id) {
        if (id.startsWith("page:tool:")) {
            const name = id.slice("page:tool:".length);
            return document.querySelector(`[data-tool="${CSS.escape(name)}"]`);
        }
        const selector = MENU_TARGETS[id];
        return selector ? document.querySelector(selector) : null;
    }

    function runMenu(id) {
        const event = new CustomEvent("plexora:menu", {detail: {id}, cancelable: true});
        if (!document.dispatchEvent(event)) return;
        const target = menuTarget(id);
        const unavailable = !target || target.disabled || target.closest(".disabled");
        if (unavailable) {
            if (id.startsWith("page:tool:") || id.startsWith("page:export") || id === "page:scalebar") {
                toast({title: "Open a sample first",
                       note: "That menu item works on the sample shown in the viewer."});
            }
            return;
        }
        target.click();
    }

    // -- the shell's own keys ----------------------------------------------------
    //
    // Off macOS the shell draws no menu bar (menu.rs: it would sit inside the
    // window, above the navbar), and a native accelerator would never fire
    // there anyway while the WebView has focus -- so these chords are run
    // from here. macOS hands key equivalents to its menu before the page sees
    // them, so there this stays out of the way. Almost none of these chords is
    // one a page or plugin can bind (plexora/api/plugin.py refuses mod+Q/W/N),
    // so nothing else is displaced. The reload keys are a browser's own, and
    // a plugin could take mod+R; none does, and ROI and Rotate both passed on
    // it because it reloads a browser tab, which is all it does here too.

    const SHELL_CHORDS = [
        {key: "n", mod: true, run: () => api.newWindow()},
        {key: "w", mod: true, run: () => invoke("close_window")},
        {key: "q", mod: true, run: () => api.quit()},
        {key: "b", mod: true, shift: true, run: () => openInBrowser()},
        {key: "F11", run: () => api.toggleFullscreen()},
        {key: "r", mod: true, run: reload},
        {key: "r", mod: true, shift: true, run: reload},
        {key: "F5", run: reload},
        {key: "F5", mod: true, run: reload},
    ];

    function shellChord(event) {
        return SHELL_CHORDS.find((chord) =>
            (chord.key.length === 1 ? event.key.toLowerCase() === chord.key : event.key === chord.key)
            && Boolean(chord.mod) === (event.ctrlKey || event.metaKey)
            && Boolean(chord.shift) === event.shiftKey
            && !event.altKey);
    }

    if (shell.platform !== "macos") {
        document.addEventListener("keydown", (event) => {
            if (event.defaultPrevented || event.repeat) return;
            const chord = shellChord(event);
            if (!chord) return;
            event.preventDefault();
            Promise.resolve(chord.run()).catch(() => {});
        });
    }

    // -- the navbar's window rows ------------------------------------------------
    //
    // What the native menu carried that a browser tab has elsewhere: Reload,
    // New Window, Full Screen, Interface Size, Show Data Folder, Show Logs
    // (base.html, `data-desktop-action`). Off macOS the navbar is the app's
    // only menu bar, so these are the only rows for them. Delegated from the
    // document, so a row is live however the navbar came to be on the page.

    const ROW_ACTIONS = {
        reload: () => reload(),
        new_window: () => api.newWindow(),
        fullscreen: () => api.toggleFullscreen(),
    };

    function runRow(id) {
        const run = ROW_ACTIONS[id] || (() => api.shellAction(id));
        return Promise.resolve(run()).catch(() => {});
    }

    document.addEventListener("click", (event) => {
        const row = event.target && typeof event.target.closest === "function"
            ? event.target.closest("[data-desktop-action]") : null;
        if (!row || row.disabled) return;
        runRow(row.getAttribute("data-desktop-action"));
    });

    /** The chord beside a window row, as this platform writes it. Printed and
     *  not bound: SHELL_CHORDS (or the Mac's own menu) already runs it, and a
     *  second binding would run it twice. */
    function keyHint(spec) {
        if (spec === "fullscreen") return shell.platform === "macos" ? "⌃⌘F" : "F11";
        const shortcuts = window.PlexoraShortcuts;
        return shortcuts && typeof shortcuts.format === "function" ? shortcuts.format(spec) : "";
    }

    function paintKeyHints() {
        if (typeof document.querySelectorAll !== "function") return;
        document.querySelectorAll("[data-key-hint]").forEach((key) => {
            key.textContent = keyHint(key.getAttribute("data-key-hint"));
        });
    }

    // -- things opened from outside ------------------------------------------------

    function navigate(url) {
        if (window.PlexoraRouter && typeof window.PlexoraRouter.go === "function") {
            window.PlexoraRouter.go(url);
        } else {
            window.location.href = url;
        }
    }

    /** Paths handed over by Explorer/Finder or a second launch: open them,
     *  importing first when they are not a sample yet. When that needs a
     *  decision, the Import dialog asks it. */
    async function openPaths(paths) {
        if (!paths || !paths.length) return;
        try {
            const response = await fetch(`${base()}/desktop/open`, {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({paths}),
            });
            const result = await response.json();
            // A `.plexora` is asked about before anything is added: the
            // Import dialog, in place. Its `url` (the Samples page, which
            // opens the same dialog) is for a page without it.
            if (response.ok && result.open === "bundle" && result.path && window.PlexoraProjectImport) {
                window.PlexoraProjectImport.open({path: result.path});
                return;
            }
            if (response.ok && result.url) {
                navigate(result.url);
                return;
            }
        } catch (error) {
            // Falls through to the dialog, which says what went wrong.
        }
        if (window.PlexoraImportSample) {
            window.PlexoraImportSample.open({paths});
        } else {
            toast({title: "Plexora could not open that", note: paths.join("\n"), tone: "warning"});
        }
    }

    async function collectOpens() {
        let items = [];
        try {
            items = await api.takePendingOpens();
        } catch (error) {
            return;
        }
        for (const item of items || []) {
            if (item.kind === "project" && item.name) {
                navigate(`${base()}/${encodeURIComponent(item.name)}`);
            } else if (item.kind === "paths") {
                await openPaths(item.paths);
            }
        }
    }

    // -- native drag and drop ----------------------------------------------------
    //
    // The shell takes file drops natively, which is what yields PATHS rather
    // than bytes -- a 40 GB slide is opened where it lies, never uploaded.
    // Re-dispatched as DOM events so any view can claim a drop over itself
    // (the figure canvas does, and so does every path field, through
    // browsePicker.js's attachDropTarget): `plexora:native-drop` is
    // cancelable, and one nobody cancels goes to the drop router
    // (dropRouter.js), which asks the server what the files are relative to
    // what is open -- or, on a page without it, opens the Import dialog with
    // the paths already in it.

    function cssPoint(position) {
        const ratio = window.devicePixelRatio || 1;
        return {x: (position?.x || 0) / ratio, y: (position?.y || 0) / ratio};
    }

    //: What the drag in progress carries. The shell names the paths when the
    //: drag ENTERS the window and never again -- every `over` arrives with
    //: none -- yet a field deciding whether to light up under the pointer
    //: needs to know what is over it. Held here so every phase says.
    let dragPaths = [];

    function onNativeDrag(phase, payload) {
        const point = cssPoint(payload?.position);
        if (phase === "leave") {
            dragPaths = [];
        } else if (payload?.paths?.length) {
            dragPaths = payload.paths.slice();
        }
        document.documentElement.classList.toggle("is-native-dragging",
                                                   phase === "enter" || phase === "over");
        document.dispatchEvent(new CustomEvent("plexora:native-drag", {
            detail: {phase, paths: dragPaths.slice(), x: point.x, y: point.y},
        }));
    }

    function onNativeDrop(payload) {
        dragPaths = [];
        document.documentElement.classList.remove("is-native-dragging");
        const paths = payload?.paths || [];
        if (!paths.length) return;
        const point = cssPoint(payload?.position);
        const event = new CustomEvent("plexora:native-drop", {
            detail: {paths, x: point.x, y: point.y}, cancelable: true,
        });
        if (!document.dispatchEvent(event)) return;
        if (window.PlexoraDropRouter) {
            window.PlexoraDropRouter.unclaimed(paths, point);
        } else if (window.PlexoraImportSample) {
            window.PlexoraImportSample.dropPaths(paths);
        } else {
            openPaths(paths);
        }
    }

    // -- downloads the server sent -------------------------------------------------

    function onDownloadFinished(payload) {
        if (!payload || payload.cancelled) return;
        if (!payload.success) {
            toast({title: `Could not save ${payload.name}`, tone: "warning"});
            return;
        }
        announceSaved(payload.path, payload.name);
        api.notifyIfAway({title: "Export saved", body: payload.name});
    }

    // -- what the WebView can draw -------------------------------------------------

    function reportCapabilities() {
        try {
            if (sessionStorage.getItem("plexora.desktop.capabilities")) return;
            sessionStorage.setItem("plexora.desktop.capabilities", "1");
        } catch (error) {
            // Storage refused: report anyway, once per page.
        }
        let webgl2 = false;
        try {
            webgl2 = Boolean(document.createElement("canvas").getContext("webgl2"));
        } catch (error) {
            webgl2 = false;
        }
        invoke("report_capabilities", {
            webgl2, offscreenCanvas: typeof OffscreenCanvas === "function",
        }).catch(() => {});
    }

    /**
     * Where the events the shell sends to this one window are heard: its
     * drags, and the menu, opens and downloads aimed at it. The global
     * `listen` hears an event whatever window it was for, so with two windows
     * open one drop, one menu pick or one finished download was handled by
     * both; the current webview's `listen` -- what Tauri's own
     * `onDragDropEvent` uses -- hears only this one's.
     */
    function windowListen() {
        try {
            const webview = tauri.webview?.getCurrentWebview?.();
            if (webview && typeof webview.listen === "function") {
                return (name, handler) => webview.listen(name, handler);
            }
        } catch (error) {
            // An older shell: the global listener, as before.
        }
        return listen;
    }

    if (typeof listen === "function") {
        const onWindow = windowListen();
        onWindow("plexora://menu", (event) => runMenu(String(event.payload?.id || "")));
        onWindow("plexora://opens-pending", () => collectOpens());
        onWindow("plexora://download-finished", (event) => onDownloadFinished(event.payload));
        onWindow("tauri://drag-enter", (event) => onNativeDrag("enter", event.payload));
        onWindow("tauri://drag-over", (event) => onNativeDrag("over", event.payload));
        onWindow("tauri://drag-leave", () => onNativeDrag("leave", null));
        onWindow("tauri://drag-drop", (event) => onNativeDrop(event.payload));
    }

    document.addEventListener("DOMContentLoaded", () => {
        collectOpens();
        reportCapabilities();
        paintKeyHints();
        document.getElementById("nav_open_in_browser")?.addEventListener("click", () => {
            openInBrowser();
        });
        offerWebsite(document.getElementById("nav_open_website"));
    });

    // -- File > Open on the Website (plexora/website_link.py) -----------------
    //
    // Shown only once the server says so: the website open to everyone (its
    // flags, the GA switch) and a project on this page. A project in the
    // library the website shares opens there in the user's browser; any other
    // gets one line saying where it has to be.

    function websiteFor(project) {
        return fetch(`${base()}/desktop/website?datasource=${encodeURIComponent(project)}`)
            .then((response) => (response.ok ? response.json() : null)).catch(() => null);
    }

    function offerWebsite(row) {
        const project = window.flaskVariables && window.flaskVariables.datasource;
        if (!row || !project) return;
        websiteFor(project).then((answer) => {
            if (!answer || !answer.shown) return;
            row.style.display = "";
            row.addEventListener("click", async () => {
                const now = await websiteFor(project);
                if (now && now.url) api.openUrl(now.url).catch(() => {});
                else if (now && now.message) toast({ title: "Not in " + now.library, note: now.message });
            });
        });
    }

    // Exposed for the probe in tests/js; not part of the page API.
    api._internal = {runMenu, menuTarget, cssPoint, openPaths, onNativeDrop, shellChord, runRow, keyHint,
                     offerWebsite};

    window.PlexoraDesktop = Object.freeze(api);
})();

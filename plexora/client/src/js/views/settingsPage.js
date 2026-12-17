/**
 * settingsPage.js
 *
 * Drives settings.html: the left rail, the Data section's locations (the
 * desktop app's from /settings/locations, the website's from the host page's
 * PlexoraStore) and its change-directory flow. Loaded only on that page.
 *
 * The flow is deliberately two-step -- Continue, then Save -- and not one. Every
 * question that decides whether this is safe is a question about the SERVER's
 * filesystem (does the directory exist, can it be written to, what is already
 * in it, would a move be a rename or an hour of copying), so the browser cannot
 * answer any of them and must not pretend to. `Continue` asks
 * /settings/data/check and renders the answer; `Save` is the first request that
 * writes anything.
 *
 * Nothing here decides policy. Which combinations are refused, and the ordering
 * that writes the setting only after a migration succeeds, live in
 * settings_routes.py and data_migration.py -- this renders their answers.
 */
(function () {
    "use strict";

    //: How often the migration progress is re-read. A migration moves whole
    //: projects, so the interval that matters is "fast enough that the last
    //: one does not look stalled", not one that tracks bytes.
    const POLL_MS = 700;

    function el(id) {
        return document.getElementById(id);
    }

    function show(node, visible) {
        if (node) node.hidden = !visible;
    }

    function text(node, value) {
        if (node) node.textContent = value == null ? "" : String(value);
    }

    function getJson(path) {
        return fetch(plexoraUrl(path)).then(readJson);
    }

    function postJson(path, body) {
        return fetch(plexoraUrl(path), {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body || {}),
        }).then(readJson);
    }

    /**
     * The parsed body, with the HTTP status attached rather than thrown.
     *
     * Every refusal from this API carries an `error` string that is written to
     * be read by a person, and a rejected promise would throw that away in
     * favour of "400 Bad Request". The status is still available for the one
     * caller that needs it (202 means a migration started).
     */
    function readJson(response) {
        return response.json()
            .catch(() => ({ error: "The server sent a reply that could not be read." }))
            .then((body) => Object.assign({ status: response.status, ok: response.ok }, body));
    }

    // -- the rail --------------------------------------------------------

    /**
     * The rail, with the open section written into the URL as `#remotes`.
     *
     * Which section is open is worth keeping across a reload: half of this
     * page's work -- adding a remote, watching a migration, fixing a node --
     * ends in refreshing to see the result, and landing back on Data every
     * time meant re-finding the section before the answer could be read.
     *
     * The hash is where it goes rather than storage, because it is already the
     * browser's own answer to "where on this page was I": it survives a
     * reload, it makes /settings#nodes a link somebody can send, and the back
     * button keeps meaning "the page before this one" as long as the writes
     * are replaceState rather than pushState -- a tab is not a destination.
     */
    function wireRail() {
        const rail = el("settings_rail");
        if (!rail) return;
        const tabs = Array.from(rail.querySelectorAll(".settings-tab"));
        const panels = Array.from(document.querySelectorAll(".settings-panel"));

        function open(wanted) {
            // An unknown hash -- a renamed section, a typo, a link from an
            // older build -- opens the first tab rather than none of them.
            const tab = tabs.find((t) => t.dataset.section === wanted) || tabs[0];
            if (!tab) return;
            tabs.forEach((other) => {
                const active = other === tab;
                other.classList.toggle("is-active", active);
                other.setAttribute("aria-current", active ? "page" : "false");
            });
            panels.forEach((panel) => {
                panel.classList.toggle("is-active",
                    panel.dataset.section === tab.dataset.section);
            });
            return tab.dataset.section;
        }

        tabs.forEach((tab) => {
            tab.addEventListener("click", () => {
                const section = open(tab.dataset.section);
                if (!section) return;
                // replaceState rather than `location.hash = ...`: assigning to
                // the hash pushes a history entry, so clicking through three
                // tabs would take three presses of Back to leave the page.
                //
                // The existing state object is passed straight back through,
                // not dropped: appRouter.js marks its own entries with one, and
                // a tab click must not turn the page's entry into somebody
                // else's as far as the router's popstate handler is concerned.
                window.history.replaceState(window.history.state, "",
                    window.location.pathname + window.location.search + "#" + section);
            });
        });

        // A hash typed into the address bar, or arrived at by Back from
        // another page, moves the rail too -- neither reloads the document.
        const onHashChange = () => open(window.location.hash.replace(/^#/, ""));
        window.addEventListener("hashchange", onHashChange);

        open(window.location.hash.replace(/^#/, ""));

        // Window-level, so it outlives this markup and has to be handed back
        // for the router to drop -- see PlexoraPage.register below.
        return () => window.removeEventListener("hashchange", onHashChange);
    }

    // -- the website's storage --------------------------------------------
    //
    // On the website projects live in this site's storage in the browser or
    // in a folder the user granted (services/browserStore.js, on the host
    // page): the Data panel says which, offers the other where this browser
    // can write into folders, and says how much the browser's storage holds
    // of what it allows and whether it has agreed to keep it.
    function webStore() {
        try {
            return window.parent?.PlexoraStore || null;
        } catch (error) {
            return null;
        }
    }

    //: The website's Python, on the host page: what it lists from each
    //: folder (/settings/locations), and its mounts made again after a change
    //: (workers/pythonWorker.js `libraries`).
    function webPython() {
        try {
            return window.parent?.PlexoraPython || null;
        } catch (error) {
            return null;
        }
    }

    //: Python's own list, for the project counts and for whether a granted
    //: folder is mounted; null where the page's Python does not answer it.
    async function webListed() {
        try {
            const state = await getJson("settings/locations");
            return state.ok && Array.isArray(state.locations) ? state.locations : null;
        } catch (error) {
            return null;
        }
    }

    /**
     * The website's rows, default first: the folder new work is saved in (or
     * this browser's own storage), then each folder added beside it. Pure:
     * `place` is PlexoraStore.current(), `kept` its locations(), `listed`
     * Python's /settings/locations (or null), `folders` whether this browser
     * can save into folders at all. Python names /data `data_root` and each
     * added folder by its mount, /library/<id>, so its ids are the store's.
     */
    function webRows(place, kept, listed, folders) {
        const python = listed || [];
        const own = python.find((location) => location.kind === "data_root") || null;
        const home = (kept || []).find((location) => location.isDefault) || null;
        const rows = [];
        if (place.kind === "folder" || place.notOpened) {
            const open = place.kind === "folder";
            rows.push({
                id: home ? home.id : "default", kind: "folder", isDefault: true,
                label: open ? place.label : place.notOpened, handle: home ? home.handle : null,
                state: open ? "available" : place.missing ? "missing" : "prompt",
                // This visit's projects are in the browser until it is reconnected.
                count: open && own ? own.project_count : null,
                desktopFinds: place.desktopFinds, missing: Boolean(place.missing),
            });
        } else {
            rows.push({
                id: "browser", kind: "browser", isDefault: true, label: "This browser",
                state: place.storage === "memory" ? "memory" : "kept",
                count: own ? own.project_count : null, chosen: Boolean(place.chosen),
                folders,
            });
        }
        for (const location of kept || []) {
            if (location.isDefault) continue;
            const mounted = python.find((other) => other.id === location.id) || null;
            const granted = location.permission === "granted";
            rows.push({
                id: location.id, kind: "folder", isDefault: false, label: location.label,
                handle: location.handle,
                state: !granted ? (location.permission === "denied" ? "denied" : "prompt")
                    : listed && !mounted ? "unmounted" : "available",
                count: mounted ? mounted.project_count : null,
            });
        }
        return rows;
    }

    //: How a website row's state reads, and its dot.
    const WEB_STATES = {
        available: { key: "available", text: "Connected" },
        kept: { key: "available", text: "Available" },
        prompt: { key: "missing", text: "Not connected" },
        denied: { key: "missing", text: "Not allowed" },
        missing: { key: "missing", text: "Not found" },
        unmounted: { key: "missing", text: "Not opened" },
        memory: { key: "missing", text: "Not kept" },
    };

    //: What the default row says keeping work there means.
    function webAbout(row) {
        if (row.kind === "browser") {
            if (row.state === "memory") {
                return "Not kept: this browser lets the site keep nothing, so projects are lost when the tab closes.";
            }
            return "Lost if this browser's data is cleared."
                + (row.folders ? "" : " Chrome and Edge can save projects in a folder on this computer.")
                + (row.chosen ? "" : " Plexora asks where to keep them the first time something is saved.");
        }
        if (row.missing) return "The folder is not where it was: it may have been moved or renamed.";
        if (row.state !== "available") {
            return "The browser needs your permission again. Until then, this visit's work is kept in the browser.";
        }
        return "Safe on this computer. " + (row.desktopFinds === false
            ? "The desktop app opens this folder once you add it under its Settings › Data."
            : "The desktop app finds it too.");
    }

    let webPlaceBusy = false;

    function webSay(message, tone) {
        show(el("settings_web_place_error"), false);
        const box = el("settings_web_place_message");
        if (box) box.dataset.tone = tone || "done";
        text(el("settings_web_place_message_body"), message);
        show(box, Boolean(message));
    }

    function webFail(message) {
        show(el("settings_web_place_message"), false);
        text(el("settings_web_place_error_body"), message);
        show(el("settings_web_place_error"), Boolean(message));
    }

    function webClear() {
        show(el("settings_web_place_message"), false);
        show(el("settings_web_place_error"), false);
    }

    /**
     * One change from a click: the card's buttons held while it runs, the
     * extra folders mounted again for Python afterwards (an added or removed
     * one, a default moved), and the card drawn again. `work` must start
     * with whatever needs the click (a folder dialog, a permission prompt):
     * it is called before anything here awaits.
     */
    async function webChange(work, done) {
        if (webPlaceBusy) return;
        webPlaceBusy = true;
        webClear();
        document.querySelectorAll("#settings_web_place button").forEach((button) => { button.disabled = true; });
        let outcome = null;
        let failed = null;
        try {
            outcome = await work();
        } catch (error) {
            failed = error;
        }
        try {
            const python = webPython();
            if (python && typeof python.libraries === "function") await python.libraries();
        } catch (error) {
            // Mounted again at the next start.
        }
        webPlaceBusy = false;
        await drawWebStorage();
        if (failed) webFail(failed.code === "projects-inside"
            ? `${failed.message} Choose the folder that holds it.` : (failed.message || String(failed)));
        else if (done) done(outcome);
    }

    function webRow(row, store) {
        const status = WEB_STATES[row.state] || WEB_STATES.available;
        const item = node("div", "plx-locations-row");
        item.setAttribute("role", "listitem");
        item.dataset.locationId = row.id;
        if (row.isDefault) item.classList.add("is-default");
        if (status.key !== "available") item.classList.add("is-missing");
        const tile = node("span", "plx-locations-icon");
        tile.setAttribute("aria-hidden", "true");
        tile.appendChild(icon(row.kind === "browser" ? "window-maximize" : row.isDefault ? "folder-open" : "folder"));
        const main = node("div", "plx-locations-main");
        const title = node("div", "plx-locations-title");
        title.appendChild(node("span", "plx-locations-label", row.label));
        const chip = node("span", "plx-locations-kind", row.kind === "browser" ? "Browser" : "Folder");
        chip.title = row.kind === "browser"
            ? "This site's own storage in this browser: nothing to choose, kept in this browser only."
            : "A folder on this computer the browser lets Plexora open.";
        title.appendChild(chip);
        if (row.isDefault) {
            const mark = node("span", "plx-locations-default");
            mark.appendChild(icon("check"));
            mark.appendChild(node("span", null, "Default"));
            mark.title = "New work is saved here.";
            title.appendChild(mark);
        }
        main.appendChild(title);
        const facts = node("div", "plx-locations-facts");
        const state = node("span", `plx-locations-state is-${status.key}`);
        state.appendChild(node("span", "plx-locations-dot"));
        state.appendChild(node("span", null, status.text));
        facts.appendChild(state);
        const count = projectCount(row.count);
        if (count) facts.appendChild(node("span", "plx-locations-count", count));
        main.appendChild(facts);
        if (row.isDefault) main.appendChild(node("div", "plx-locations-about", webAbout(row)));

        const actions = node("div", "plx-locations-actions");
        const button = (label, glyph, run, done) => {
            const made = rowButton(label, glyph, null, () => webChange(run, done));
            actions.appendChild(made);
            return made;
        };
        if (row.isDefault && row.kind === "browser" && row.folders) {
            // A folder from the click; this browser's projects come along.
            button("Save on this computer…", "folder-plus",
                   () => store.switchTo("folder", null, { reload: false }),
                   (done) => { if (done) webSay(`Your work is saved in ${done.label || "the folder"} from now on.`); });
        }
        if (row.isDefault && row.kind === "folder" && row.state !== "available") {
            button("Reconnect", "plug", () => store.reconnect(), (done) => {
                if (!done) return;
                if (done.ok) {
                    // Both versions of what changed on both sides are kept: said so.
                    if (!window.PlexoraOnboarding?.noticeCopies?.()) webSay(`${done.label || row.label} is open again.`);
                } else if (done.reason === "denied") webFail("The browser did not allow Plexora to open it.");
                else if (done.reason === "missing") webFail("The folder is not where it was. Choose it again with Set up again.");
                else if (done.reason !== "none") webFail(done.error || "That did not work.");
            });
        }
        if (!row.isDefault) {
            // Not allowed this visit, or allowed and not mounted: either way
            // the browser is asked from the click and the worker mounts again.
            if (row.state !== "available") {
                button("Reconnect", "plug", () => row.handle.requestPermission({ mode: "readwrite" }), (state) => {
                    if (state === "granted") webSay(`${row.label} is open again.`);
                    else webFail(`The browser did not allow Plexora to open ${row.label}.`);
                });
            }
            button("Make default", null, async () => {
                const place = store.current();
                if (place.kind === "browser" && !place.notOpened) {
                    // This browser's storage is no folder to keep beside the
                    // new default: what it holds comes along instead of
                    // dropping out of the list.
                    await row.handle.requestPermission({ mode: "readwrite" });
                    const done = await store.adoptWorkspace(row.handle, { init: true });
                    await store.removeLocation(row.id);
                    return done;
                }
                return store.setDefault(row.id);
            }, () => webSay(`New work is saved in ${row.label} from now on.`));
            button("Remove", null, () => store.removeLocation(row.id),
                   () => webSay(`${row.label} is off the list. Nothing in the folder was changed.`));
        }
        item.append(tile, main, actions);
        return item;
    }

    async function drawWebPlace() {
        const list = el("settings_web_locations");
        if (!list) return;
        const store = webStore();
        const place = store ? store.current() : { kind: "browser" };
        const folders = Boolean(store && store.canWriteFolders());
        let kept = [];
        try {
            kept = store && typeof store.locations === "function" ? await store.locations() : [];
        } catch (error) {
            kept = [];
        }
        const listed = await webListed();
        const rows = webRows(place, kept, listed, folders);
        const saving = el("settings_web_place_saving");
        if (saving) {
            saving.replaceChildren(node("span", null, "New work is saved in "),
                                   node("strong", null, rows[0].kind === "browser" ? "this browser" : rows[0].label),
                                   node("span", null, "."));
        }
        list.replaceChildren(...rows.map((row) => webRow(row, store || {})));
        el("settings_web_place")?.setAttribute("aria-busy", "false");

        const add = el("settings_web_add_folder");
        show(add, folders && Boolean(store && store.addLocation));
        if (add) add.disabled = webPlaceBusy;
        if (add) add.onclick = () => webChange(async () => {
            // The folder dialog first: nothing is awaited before it.
            let added = await store.addLocation();
            if (added && !added.added && added.reason === "not-a-workspace") {
                const look = added.look || {};
                const answer = await window.PlexoraConfirm?.choose?.({
                    title: `Make “${look.name || "this folder"}” a workspace?`,
                    body: [look.kind === "empty"
                        ? "It is empty. Plexora adds a workspace.json and a projects folder to it, and keeps projects there."
                        : "It holds other files. Plexora adds a workspace.json and a projects folder beside them "
                          + "and changes nothing else."],
                    choices: [{ value: "init", label: "Set it up", kind: "primary", focus: true }],
                    close: true,
                });
                if (answer !== "init") return null;
                added = await store.addLocation({ handle: added.handle, init: true });
            }
            return added;
        }, (added) => {
            if (!added) return;
            if (!added.added && added.reason === "already") {
                webSay("That folder is already listed.", "info");
            } else if (added.added) {
                const count = projectCount(((added.look || {}).projects || []).length);
                webSay(`Added ${added.location.label}${count ? `: ${count.toLowerCase()}` : ""}.`);
            }
        });

        // "Set up again": the onboarding, whatever was chosen before (views/
        // webOnboarding.js), the way to move back into this browser too.
        const again = el("settings_web_setup_again");
        const onboarding = window.PlexoraOnboarding;
        show(again, Boolean(onboarding && onboarding.open));
        if (again) {
            again.disabled = webPlaceBusy;
            again.title = place.chosen === false ? "Choose where Plexora keeps your work."
                : "Choose again where Plexora keeps your work: a folder, or this browser.";
            again.onclick = () => webChange(() => onboarding.open({ reason: "settings" }), null);
        }
    }

    //: Saving into the files the user opened (services/sourceWrites.js, on
    //: the host page): off by default, one switch.
    function drawWebWrites() {
        let writes = null;
        try {
            writes = window.parent?.PlexoraSourceWrites || null;
        } catch (error) {
            writes = null;
        }
        const card = el("settings_web_writes");
        const box = el("settings_web_writes_on");
        show(card, Boolean(writes));
        if (!writes || !box) return;
        const folders = Boolean(webStore()?.canWriteFolders());
        const say = () => text(el("settings_web_writes_meta"), box.checked
            ? (folders ? "Gates, QC and ROI columns are saved into the table you opened; the browser asks once per file."
                       : "Gates, QC and ROI columns come back as a download of the updated table.")
            : "Off: Plexora never changes your files.");
        box.checked = writes.allowed();
        say();
        box.onchange = () => {
            box.checked = writes.setAllowed(box.checked);
            say();
        };
    }

    //: The pyramids the page made of the user's files (services/
    //: derivedIndex.js, on the host page): where each is kept, and Move to
    //: Plexora's folder, Reconnect (a folder the browser opens again after a
    //: click), Rebuild (a mask's) and Delete.
    function webDerived() {
        try {
            return window.parent?.PlexoraDerived || null;
        } catch (error) {
            return null;
        }
    }

    async function drawWebCopies() {
        const derived = webDerived();
        const card = el("settings_web_copies");
        show(card, Boolean(derived));
        if (!derived || !card) return;
        const meta = el("settings_web_copies_meta");
        const list = el("settings_web_copies_list");
        let copies = [];
        let usage = null;
        try {
            [copies, usage] = await Promise.all([derived.list(), derived.usage()]);
        } catch (error) {
            text(meta, "Unknown");
            return;
        }
        const notes = [copies.length
            ? `${copies.length} kept; each is made once and used again on every visit.`
            : "None yet: a flat image or mask gets one the first time it is opened."];
        if (usage) {
            notes.push(`In this browser: pyramids ${humanBytes(usage.derived)}, projects ${humanBytes(usage.state)}, `
                       + `caches ${humanBytes(usage.other)}.`);
        }
        text(meta, notes.join(" "));
        if (list) list.replaceChildren(...copies.map((row) => webCopyRow(row, derived)));
    }

    function webCopyRow(row, derived) {
        const item = document.createElement("div");
        item.className = "settings-web-copy";
        const head = document.createElement("div");
        head.className = "settings-node-head";
        const name = document.createElement("div");
        name.className = "settings-path";
        name.textContent = row.name;
        head.appendChild(name);
        const state = row.state === "waiting" ? "Waiting for access" : row.state === "missing" ? "Missing"
            : row.moveFailed ? "Not moved" : null;
        if (state) {
            const badge = document.createElement("span");
            badge.className = "settings-node-state";
            badge.textContent = state;
            head.appendChild(badge);
        }
        item.appendChild(head);
        const facts = [row.kind === "labels" ? "Mask pyramid" : "Image pyramid", `in ${row.place}`];
        if (row.bytes) facts.push(humanBytes(row.bytes));
        const line = document.createElement("div");
        line.className = "settings-meta";
        line.textContent = facts.join(" · ")
            + (row.state !== "ready" && row.why ? `. ${row.why[0].toUpperCase()}${row.why.slice(1)}.` : "")
            + (row.moveFailed ? `. Could not move it: ${row.moveFailed}.` : "");
        item.appendChild(line);
        const actions = document.createElement("div");
        actions.className = "settings-actions";
        const place = webStore()?.current?.() || {};
        const folder = place.label || place.notOpened || "Plexora's folder";
        const own = row.home !== "beside";
        const button = (label, run) => {
            const node = document.createElement("button");
            node.type = "button";
            node.className = "btn btn-outline-light";
            node.textContent = label;
            node.addEventListener("click", async () => {
                node.disabled = true;
                try {
                    const done = await run();
                    if (done && done.reload) webCopiesNeedReload();
                } catch (error) {
                    text(line, `That did not work: ${error?.message || error}`);
                }
                drawWebCopies();
            });
            actions.appendChild(node);
        };
        if (row.canMove || (row.moveFailed && (row.home === "opfs" || row.home === "indexeddb"))) {
            button(`Move to ${folder}`, () => derived.move(row.path));
        }
        if (row.state === "waiting") button("Reconnect", () => derived.reconnect());
        if (own && row.kind === "labels") button("Rebuild", () => derived.remove(row.path));
        button(own ? "Delete" : "Forget", async () => {
            if (own && row.kind !== "labels" && window.PlexoraConfirm?.choose) {
                const sure = await window.PlexoraConfirm.choose({
                    title: `Delete ${row.name}?`,
                    body: "A project opened from it will need its image imported again.",
                    choices: [{ value: "keep", label: "Keep" },
                              { value: "delete", label: "Delete", kind: "danger", focus: true }],
                    close: true,
                    inline: true,
                });
                if (sure !== "delete") return null;
            }
            return derived.remove(row.path);
        });
        item.appendChild(actions);
        return item;
    }

    //: A copy Python had open is gone: said once, with the way to finish.
    function webCopiesNeedReload() {
        const meta = el("settings_web_copies_meta");
        if (!meta || meta.querySelector(".settings-web-copies-reload")) return;
        const again = document.createElement("button");
        again.type = "button";
        again.className = "btn btn-primary settings-web-copies-reload";
        again.textContent = "Restart Plexora to finish";
        again.addEventListener("click", () => {
            try {
                window.parent.location.reload();
            } catch (error) {
                window.location.reload();
            }
        });
        meta.appendChild(again);
    }

    async function drawWebStorage() {
        drawWebPlace();
        drawWebWrites();
        drawWebCopies();
        const used = el("settings_web_storage_used");
        const meta = el("settings_web_storage_meta");
        const keep = el("settings_web_keep");
        try {
            const estimate = await navigator.storage.estimate();
            const kept = navigator.storage.persisted ? await navigator.storage.persisted() : false;
            text(used, `${humanBytes(estimate.usage || 0)} of the ${humanBytes(estimate.quota || 0)} this browser allows`);
            text(meta, kept ? "The browser keeps it until you clear this site's data."
                            : "The browser may clear it when the disk runs short of room.");
            // Where projects can only be kept here (Firefox, Safari: no folder
            // on the computer), the browser is asked to keep them, from the click.
            const store = webStore();
            show(keep, !kept && Boolean(navigator.storage.persist) && Boolean(store) && !store.canWriteFolders());
            if (keep) {
                keep.onclick = async () => {
                    const granted = await navigator.storage.persist().catch(() => false);
                    if (granted) drawWebStorage();
                    else text(meta, "This browser did not agree to keep it.");
                };
            }
        } catch (error) {
            text(used, "Unknown");
            show(keep, false);
        }
    }

    // -- the data section ------------------------------------------------

    function DataSection() {
        this.checked = null;   // the last /check answer, or null before Continue
        this.polling = null;
    }

    DataSection.prototype.start = function () {
        this.wire();
        this.refresh();
        // A migration survives the page: it runs in a server thread, so a
        // reload during one has to find it rather than show an idle form.
        getJson("settings/data/migration").then((job) => {
            if (job && job.status === "running" && !this.stopped) this.watch();
        });
    };

    /** The page is going: no tick may follow, including one whose request is
     *  out now (it would otherwise reschedule itself when it lands). */
    DataSection.prototype.stop = function () {
        this.stopped = true;
        window.clearTimeout(this.polling);
        this.polling = null;
    };

    DataSection.prototype.wire = function () {
        const check = el("settings_check");
        const save = el("settings_save");
        const cancel = el("settings_cancel");
        const quit = el("settings_quit");
        const input = el("settings_new_path");
        const browse = el("settings_browse");

        if (check) check.addEventListener("click", () => this.check());
        if (save) save.addEventListener("click", () => this.save());
        if (cancel) cancel.addEventListener("click", () => this.reset());
        if (quit) {
            quit.addEventListener("click", () => {
                // In the desktop app, Quit is the app's: it closes the window
                // and stops the server it started.
                if (window.PlexoraDesktop) {
                    window.PlexoraDesktop.quit();
                    return;
                }
                // Same endpoint the navbar's Quit uses. The server answers
                // and then stops, so the page may or may not hear back.
                fetch(plexoraUrl("shutdown"), { method: "POST" }).catch(() => {});
            });
        }
        if (input) {
            input.addEventListener("keydown", (event) => {
                if (event.key === "Enter") {
                    event.preventDefault();
                    this.check();
                }
            });
            // Editing the path invalidates the review below it, which was
            // computed for the old text and would otherwise stay on screen
            // describing a directory that is no longer in the box.
            input.addEventListener("input", () => {
                if (this.checked) this.reset(true);
            });
        }
        if (browse && typeof attachBrowseButton === "function") {
            attachBrowseButton(browse, input, { mode: "directory" });
        }
    };

    DataSection.prototype.refresh = function () {
        return getJson("settings/data").then((state) => {
            if (state.error) return this.fail(state.error);
            this.render(state);
            return state;
        });
    };

    DataSection.prototype.render = function (state) {
        text(el("settings_current_path"), state.in_use);

        const count = state.entry_count;
        const items = count === 1 ? "1 item" : count + " items";
        text(el("settings_current_meta"),
             items + " · chosen by " + state.rule);

        const pending = Boolean(state.pending);
        show(el("settings_pending"), pending);
        if (pending) {
            text(el("settings_pending_body"),
                 "Saved: " + state.pending + ". Plexora is still serving from "
                 + state.in_use + " and will use the new directory the next time "
                 + "it starts."
                 // Saves are refused from the move on (settings_routes
                 // _state.moved_away), so say it before one is.
                 + (state.moved_away ? " Changes cannot be saved until then: "
                    + "restart Plexora to keep working." : ""));
        }

        const locked = Boolean(state.env_override);
        show(el("settings_env_lock"), locked);
        if (locked) {
            text(el("settings_env_body"),
                 state.env_override + " is set for this server and overrides the "
                 + "stored setting. Unset it and restart Plexora to choose a "
                 + "directory here.");
        }
        // Hidden rather than disabled: a form that cannot do anything is not
        // worth the room, and the notice above it already says why.
        show(el("settings_data_form"), !locked);
        // Shared directories are rows of the Locations card (LocationsSection).
    };

    DataSection.prototype.check = function () {
        const input = el("settings_new_path");
        const wanted = input ? input.value.trim() : "";
        if (!wanted) {
            return this.fail("Enter a directory path, or use Browse to pick one.");
        }
        this.clearError();
        return postJson("settings/data/check", { path: wanted }).then((result) => {
            if (result.error) return this.fail(result.error);
            this.checked = result;
            this.renderReview(result);
        });
    };

    DataSection.prototype.renderReview = function (result) {
        text(el("settings_review_path"), result.path);

        const facts = [];
        if (result.is_current) {
            facts.push(["fa-circle-info", "This is already the current data directory."]);
        } else if (!result.exists) {
            facts.push(["fa-plus", "Does not exist yet — it will be created."]);
        } else if (result.entries_here === 0) {
            facts.push(["fa-check", "Exists and is empty."]);
        } else {
            facts.push(["fa-folder", "Exists."]);
        }
        facts.push(result.writable
            ? ["fa-check", "Plexora can write to it."]
            : ["fa-triangle-exclamation", "Plexora cannot write to it."]);
        facts.push(["fa-copy", result.entry_count === 0
            ? "There is nothing in the current directory to bring along."
            : (result.entry_count === 1 ? "1 item" : result.entry_count + " items")
              + " could be brought along."]);

        const list = el("settings_review_facts");
        if (list) {
            list.innerHTML = "";
            facts.forEach(([icon, line]) => {
                const item = document.createElement("li");
                const mark = document.createElement("span");
                mark.className = "fas " + icon;
                mark.setAttribute("aria-hidden", "true");
                item.appendChild(mark);
                item.appendChild(document.createTextNode(" " + line));
                list.appendChild(item);
            });
        }

        // Problems and collisions are reported apart from the facts because
        // they are the reason the two migrating options are unavailable, and a
        // greyed radio with no stated cause reads as a broken control.
        const blockers = [].concat(result.problems || [],
                                   (result.collisions || []).map(
                                       (name) => "Already in the new directory: " + name));
        const blockerBox = el("settings_review_blockers");
        show(blockerBox, blockers.length > 0);
        if (blockerBox) {
            blockerBox.innerHTML = "";
            if (blockers.length) {
                const heading = document.createElement("strong");
                heading.textContent = result.collisions && result.collisions.length
                    ? "Projects cannot be brought along:"
                    : "Projects cannot be brought along here:";
                blockerBox.appendChild(heading);
                const ul = document.createElement("ul");
                blockers.forEach((line) => {
                    const item = document.createElement("li");
                    item.textContent = line;
                    ul.appendChild(item);
                });
                blockerBox.appendChild(ul);
            }
        }

        text(el("settings_choice_none_note"), result.entry_count === 0
            ? "There is nothing in the current directory to move."
            : "Plexora will start empty in the new directory.");
        // The one number that changes how long this takes by orders of
        // magnitude, so it is said before the choice rather than after it.
        text(el("settings_choice_move_note"), result.same_filesystem
            ? "Same filesystem — this is a rename and will be immediate."
            : "A different filesystem — files are copied, then removed. "
              + "This can take a while.");

        const allow = Boolean(result.can_migrate);
        document.querySelectorAll('input[name="settings_migrate"]').forEach((radio) => {
            if (radio.value === "none") return;
            radio.disabled = !allow;
            if (!allow && radio.checked) {
                const none = document.querySelector('input[name="settings_migrate"][value="none"]');
                if (none) none.checked = true;
            }
        });

        const save = el("settings_save");
        if (save) save.disabled = Boolean(result.is_current);
        show(el("settings_review"), true);
    };

    DataSection.prototype.chosenMode = function () {
        const picked = document.querySelector('input[name="settings_migrate"]:checked');
        return picked ? picked.value : "none";
    };

    DataSection.prototype.save = function () {
        if (!this.checked) return Promise.resolve();
        const mode = this.chosenMode();
        const save = el("settings_save");
        if (save) save.disabled = true;
        this.clearError();

        return postJson("settings/data", { path: this.checked.path, migrate: mode })
            .then((result) => {
                if (result.error) {
                    if (save) save.disabled = false;
                    return this.fail(result.error);
                }
                this.reset();
                if (result.status === 202) {
                    this.watch();
                    return null;
                }
                return this.refresh();
            });
    };

    DataSection.prototype.watch = function () {
        show(el("settings_progress"), true);
        const tick = () => {
            getJson("settings/data/migration").then((job) => {
                if (this.stopped) return;
                this.renderProgress(job);
                if (job.status === "running") {
                    this.polling = window.setTimeout(tick, POLL_MS);
                    return;
                }
                this.polling = null;
                if (job.status === "error") {
                    show(el("settings_progress"), false);
                    this.fail(job.error || "The migration failed.");
                }
                // Refreshed either way: on success the setting has just been
                // written by the job's own last step, and the pending banner is
                // the only thing that says a restart is needed.
                this.refresh();
            });
        };
        tick();
    };

    DataSection.prototype.renderProgress = function (job) {
        const total = job.total || 0;
        const done = job.done || 0;
        const fill = el("settings_progress_fill");
        if (fill) {
            fill.style.width = total ? Math.round((done / total) * 100) + "%" : "0%";
        }
        if (job.status === "done") {
            if (!this.announcedDone) {
                this.announcedDone = true;
                window.PlexoraDesktop?.notifyIfAway({
                    title: "Data folder moved",
                    body: (job.migrated || []).length + " moved to " + (job.target || ""),
                });
            }
            text(el("settings_progress_title"), "Finished");
            text(el("settings_progress_detail"),
                 (job.migrated || []).length + " moved to " + (job.target || ""));
            return;
        }
        text(el("settings_progress_title"),
             job.mode === "copy" ? "Copying…" : "Moving…");
        text(el("settings_progress_detail"),
             total ? (done + " of " + total + (job.current ? " · " + job.current : ""))
                   : "Preparing…");
    };

    /** Put the form back to its resting state. `keepText` is for the case
     *  where the user is editing the path: clearing the box they are typing in
     *  would be the one thing they did not ask for. */
    DataSection.prototype.reset = function (keepText) {
        this.checked = null;
        show(el("settings_review"), false);
        const save = el("settings_save");
        if (save) save.disabled = false;
        if (!keepText) {
            const input = el("settings_new_path");
            if (input) input.value = "";
        }
    };

    DataSection.prototype.fail = function (message) {
        text(el("settings_error_body"), message);
        show(el("settings_error"), true);
        return null;
    };

    DataSection.prototype.clearError = function () {
        show(el("settings_error"), false);
    };

    // -- locations ---------------------------------------------------------
    //
    // Every folder Plexora lists projects from (server/models/library.py),
    // one row each, and the default one -- where a new project is saved --
    // marked. Like the data-directory flow above, nothing here decides what
    // may be done: each change is the route's to accept or refuse, and the
    // page draws the state the route answers with. What the page does decide
    // is what to OFFER, so a button the route would refuse is shown greyed
    // with the reason on it, rather than offered and then refused.

    //: Each kind as a row names it: the chip, the tile's icon (Font Awesome 7
    //: names) and what the chip's tooltip says it is. The website draws its
    //: own rows (WebLocations) and the project cards their own chips
    //: (openProjectPage.js); the icons are the same three files' choice.
    const LOCATION_KINDS = {
        data_root: { chip: "App data", icon: "hard-drive",
                     about: "Plexora's own data directory." },
        library: { chip: "Library", icon: "folder-open",
                   about: "The workspace the desktop app and the website both use." },
        legacy: { chip: "Older layout", icon: "box-archive",
                  about: "Where the website used to keep projects, one folder too deep. "
                         + "Listed so nothing kept there is lost." },
        workspace: { chip: "Workspace", icon: "folder",
                     about: "A workspace added here." },
        shared: { chip: "Shared", icon: "users",
                  about: "A site-managed folder other people open too: read-only here. "
                         + "Changed with plexora config set shared-dirs." },
    };

    function kindOf(location) {
        return LOCATION_KINDS[location && location.kind] || LOCATION_KINDS.workspace;
    }

    function projectCount(count) {
        if (count === null || count === undefined) return "";
        if (count === 0) return "No projects yet";
        return count === 1 ? "1 project" : `${count} projects`;
    }

    //: available / not mounted / read-only, as the row's state says it.
    function locationState(location) {
        if (!location.available) return { key: "missing", text: "Not mounted" };
        if (!location.writable) return { key: "readonly", text: "Read-only" };
        return { key: "available", text: "Available" };
    }

    //: The folder a path is in, by whichever separator the server's paths
    //: use: the page runs on another machine than the files may, so it never
    //: guesses the platform -- the path says.
    function parentOf(path) {
        const text = String(path || "").replace(/[\\/]+$/, "");
        const cut = Math.max(text.lastIndexOf("/"), text.lastIndexOf("\\"));
        return cut > 0 ? text.slice(0, cut) : text;
    }

    function joinPath(dir, name) {
        const sep = String(dir).includes("\\") && !String(dir).includes("/") ? "\\" : "/";
        return String(dir).replace(/[\\/]+$/, "") + sep + name;
    }

    function samePath(a, b) {
        const norm = (p) => String(p || "").replace(/[\\/]+$/, "").replace(/\\/g, "/");
        return Boolean(a) && norm(a) === norm(b);
    }

    //: What Tidy up moves, from where to where: the older nested folder's
    //: projects/ and pyramids/, one folder up (library.py `tidy`).
    function tidyMoves(location) {
        const from = location.workspace || parentOf(location.path);
        const to = parentOf(from);
        return ["projects", "pyramids"].map((name) => ({
            name, from: joinPath(from, name), to: joinPath(to, name) }));
    }

    /**
     * What a row offers, and for each offer either null (go ahead) or the
     * sentence that says why not -- the same refusals the routes give, so a
     * greyed button explains itself before it is pressed:
     *   makeDefault  every location but the default; refused for the older
     *                nested folder, a shared one, one not mounted or one
     *                Plexora cannot write to;
     *   remove       workspaces added here only (the others are found, not
     *                added, and come back on the next start);
     *   tidy         the older nested folder only, and only while
     *                Documents/Plexora/projects holds nothing to merge with.
     * A list `PLEXORA_LIBRARY_PATH` names is the environment's: nothing is
     * added to it, taken off it or moved here. Where new projects go is still
     * the settings file's, so Make default stays.
     */
    function locationActions(location, state) {
        const pinned = state && state.env_override
            ? `${state.env_override} decides which folders are listed.` : null;
        const listed = (state && state.locations) || [];
        const makeDefault = { shown: !location.is_default, why: null };
        if (location.kind === "legacy") {
            makeDefault.why = "New projects do not go into the older nested folder. Tidy it up first.";
        } else if (location.kind === "shared") {
            makeDefault.why = "A shared folder is read-only here.";
        } else if (!location.available) {
            makeDefault.why = "This folder is not there right now.";
        } else if (!location.writable) {
            makeDefault.why = "Plexora cannot write to this folder.";
        }
        const remove = { shown: location.kind === "workspace", why: pinned };
        const tidy = { shown: location.kind === "legacy", why: pinned };
        if (tidy.shown && !tidy.why) {
            if (!location.available) {
                tidy.why = "This folder is not there right now.";
            } else {
                const target = tidyMoves(location)[0].to;
                const there = listed.find((other) => other !== location && samePath(other.path, target));
                if (there && there.project_count) {
                    tidy.why = `${target} already holds projects, so the two are not merged here. `
                               + "Move what you need by hand.";
                }
            }
        }
        return { makeDefault, remove, tidy };
    }

    function node(tag, className, value) {
        const made = document.createElement(tag);
        if (className) made.className = className;
        if (value !== undefined && value !== null) made.textContent = value;
        return made;
    }

    function icon(name) {
        const glyph = node("span", `fas fa-${name}`);
        glyph.setAttribute("aria-hidden", "true");
        return glyph;
    }

    /**
     * A row's button. One the route would refuse stays focusable and keeps
     * its tooltip -- a disabled button shows neither -- and is marked
     * `aria-disabled`; pressing it says why, in the card's own line.
     */
    function rowButton(label, glyph, why, run, onRefused) {
        const button = node("button", "btn btn-sm btn-outline-light plx-locations-action");
        button.type = "button";
        if (glyph) button.appendChild(icon(glyph));
        button.appendChild(node("span", null, label));
        if (why) {
            button.setAttribute("aria-disabled", "true");
            button.classList.add("is-unavailable");
            button.title = why;
        }
        button.addEventListener("click", () => {
            if (button.getAttribute && button.getAttribute("aria-disabled") === "true") {
                if (why && onRefused) onRefused(why);
                return;
            }
            run(button);
        });
        return button;
    }

    function LocationsSection() {
        this.state = null;
        this.busy = false;
        this.where = "local";
        this.place = null;
    }

    LocationsSection.prototype.start = function () {
        this.wire();
        return this.refresh();
    };

    LocationsSection.prototype.wire = function () {
        const opener = el("settings_location_open");
        const form = el("settings_location_form");
        const input = el("settings_location_path");
        const add = el("settings_location_add");
        const browse = el("settings_location_browse");
        if (opener && form) {
            opener.addEventListener("click", () => {
                const opening = form.hidden;
                show(form, opening);
                opener.setAttribute("aria-expanded", opening ? "true" : "false");
                if (opening && input && input.focus) input.focus();
            });
        }
        if (add) add.addEventListener("click", () => this.add());
        if (input) {
            input.addEventListener("keydown", (event) => {
                if (event.key !== "Enter") return;
                event.preventDefault();
                this.add();
            });
        }
        if (browse && input && typeof attachBrowseButton === "function") {
            attachBrowseButton(browse, input, { mode: "directory" });
        }
        // Which machine, asked as every path field asks it. A location is a
        // folder on the computer Plexora runs on: a server's workspace opens
        // when Plexora runs there, so the field says so rather than taking a
        // path this Plexora cannot read.
        const Chip = window.PlexoraMachineChip;
        if (Chip && input) {
            const chip = Chip.create({
                current: () => ({ where: this.where, place: this.place }),
                onPick: (where, place) => {
                    this.where = where;
                    this.place = where === Chip.REMOTE ? place : null;
                    input.value = "";
                    this.paintForm();
                },
                what: "the workspace",
            });
            Chip.wrap(input, chip);
        }
    };

    //: The add form as the machine and the environment allow it.
    LocationsSection.prototype.paintForm = function () {
        const pinned = Boolean(this.state && this.state.env_override);
        const away = this.where === "remote";
        const opener = el("settings_location_open");
        if (opener) {
            opener.disabled = pinned;
            opener.title = pinned ? `${this.state.env_override} decides which folders are listed.` : "";
        }
        if (pinned) show(el("settings_location_form"), false);
        ["settings_location_path", "settings_location_add", "settings_location_browse"].forEach((id) => {
            const control = el(id);
            if (control) control.disabled = away || pinned || this.busy;
        });
        text(el("settings_location_hint"), away
            ? `Locations are folders on the computer Plexora runs on. A workspace on ${
                (this.place && this.place.label) || "a server"} opens when Plexora runs there (Remote servers).`
            : "A folder with a workspace.json in it, or with a projects folder holding a config.json. "
              + "Nothing in it is moved or changed.");
    };

    LocationsSection.prototype.refresh = function () {
        return getJson("settings/locations").then((state) => {
            if (state.error || !Array.isArray(state.locations)) {
                return this.fail(state.error || "The list of locations could not be read.");
            }
            this.render(state);
            return state;
        }, () => this.fail("Plexora did not answer. Is it still running?"));
    };

    LocationsSection.prototype.render = function (state) {
        this.state = state;
        const card = el("settings_locations");
        if (card) card.setAttribute("aria-busy", this.busy ? "true" : "false");
        const saving = el("settings_locations_saving");
        if (saving) {
            const chosen = state.default_save || {};
            saving.replaceChildren(node("span", null, "New projects are saved in "),
                                   node("strong", null, chosen.label || chosen.path || "the data folder"),
                                   node("span", null, "."));
            saving.title = chosen.path || "";
        }
        const pinned = Boolean(state.env_override);
        show(el("settings_locations_env"), pinned);
        if (pinned) {
            text(el("settings_locations_env_body"),
                 `${state.env_override} is set for this server and names the folders listed here, so `
                 + `none can be added, removed or tidied up. Unset it and restart Plexora to change the list.`);
        }
        const list = el("settings_locations_list");
        if (list) list.replaceChildren(...state.locations.map((location) => this.row(location)));
        this.paintForm();
    };

    LocationsSection.prototype.row = function (location) {
        const kind = kindOf(location);
        const status = locationState(location);
        const row = node("div", "plx-locations-row");
        row.setAttribute("role", "listitem");
        row.dataset.locationId = location.id;
        if (location.is_default) row.classList.add("is-default");
        if (status.key !== "available") row.classList.add(`is-${status.key}`);

        const tile = node("span", "plx-locations-icon");
        tile.setAttribute("aria-hidden", "true");
        tile.appendChild(icon(kind.icon));

        const main = node("div", "plx-locations-main");
        const title = node("div", "plx-locations-title");
        title.appendChild(node("span", "plx-locations-label", location.label));
        const chip = node("span", "plx-locations-kind", kind.chip);
        chip.title = location.kind === "data_root" && location.rule
            ? `${kind.about} Chosen by ${location.rule}.` : kind.about;
        title.appendChild(chip);
        if (location.is_default) {
            const mark = node("span", "plx-locations-default");
            mark.appendChild(icon("check"));
            mark.appendChild(node("span", null, "Default"));
            mark.title = "New projects are saved here.";
            title.appendChild(mark);
        }
        // The workspace a user picked and recognises; the projects folder
        // inside it, where config.json is, on hover.
        const where = node("div", "plx-locations-path", location.workspace || location.path);
        if (location.workspace) where.title = `Projects listed from ${location.path}`;
        const facts = node("div", "plx-locations-facts");
        const state = node("span", `plx-locations-state is-${status.key}`);
        state.appendChild(node("span", "plx-locations-dot"));
        state.appendChild(node("span", null, status.text));
        facts.appendChild(state);
        const count = projectCount(location.project_count);
        if (count) facts.appendChild(node("span", "plx-locations-count", count));
        main.append(title, where, facts);

        const actions = node("div", "plx-locations-actions");
        const offer = locationActions(location, this.state);
        const refused = (why) => this.say(why, "info");
        if (offer.tidy.shown) {
            actions.appendChild(rowButton("Tidy up…", "broom", offer.tidy.why,
                                          (button) => this.tidy(location, button), refused));
        }
        if (offer.makeDefault.shown) {
            actions.appendChild(rowButton("Make default", null, offer.makeDefault.why,
                                          (button) => this.makeDefault(location, button), refused));
        }
        if (offer.remove.shown) {
            actions.appendChild(rowButton("Remove", null, offer.remove.why,
                                          (button) => this.remove(location, button), refused));
        }
        row.append(tile, main, actions);
        return row;
    };

    /**
     * One change, sent and answered: the card's buttons held while it runs
     * (two changes to one list at once would each be answered with a list
     * the other has already changed), the new state drawn from the answer,
     * and the refusal shown as the route wrote it.
     */
    LocationsSection.prototype.change = async function (method, path, body, button, working, where) {
        if (this.busy) return null;
        this.busy = true;
        this.clear();
        const label = button ? button.textContent : "";
        if (button && working) button.textContent = working;
        document.querySelectorAll("#settings_locations button").forEach((other) => { other.disabled = true; });
        let answer;
        try {
            answer = await fetch(plexoraUrl(path), {
                method,
                headers: { "Content-Type": "application/json" },
                body: body ? JSON.stringify(body) : undefined,
            }).then(readJson);
        } catch (error) {
            answer = { ok: false, error: "Plexora did not answer. Is it still running?" };
        }
        this.busy = false;
        if (button && working) button.textContent = label;
        if (!answer.ok || answer.error || !Array.isArray(answer.locations)) {
            if (this.state) this.render(this.state);
            this.fail(answer.error || "That did not work.", where);
            return null;
        }
        this.render(answer);
        return answer;
    };

    LocationsSection.prototype.makeDefault = async function (location) {
        const answer = await this.change("POST", "settings/locations/default", { id: location.id },
                                         null, null);
        if (answer) this.say(`New projects are saved in ${location.label} from now on.`);
    };

    LocationsSection.prototype.remove = async function (location) {
        const answer = await this.change("DELETE", `settings/locations/${encodeURIComponent(location.id)}`,
                                         null, null, null);
        if (answer) {
            this.say(`${location.label} is off the list. Nothing in it was changed; `
                     + "add it again to list its projects.");
        }
    };

    /**
     * The one change here that moves files, so it says exactly what moves
     * where before anything does, and runs only on the dialog's own button.
     * The move is a rename on one disk (the usual case: the two folders are
     * one level apart) and a copy checked before the original goes otherwise
     * (library.py `_move`).
     */
    LocationsSection.prototype.tidy = async function (location, button) {
        const confirm = window.PlexoraConfirm;
        if (!confirm || typeof confirm.choose !== "function") {
            this.fail("Plexora could not ask first, so nothing was moved.");
            return;
        }
        const moves = tidyMoves(location);
        const content = node("div", "plx-locations-tidy");
        const list = node("ul", "plx-locations-moves");
        moves.forEach((move) => {
            const item = node("li", "plx-locations-move");
            item.append(node("span", "plx-locations-move-from", move.from),
                        icon("arrow-down"),
                        node("span", "plx-locations-move-to", move.to));
            list.appendChild(item);
        });
        content.append(list, node("p", "plx-confirm-body",
            "Each one is renamed into place, or copied and checked before the original is "
            + "removed. A pyramid already in the new folder is kept, and the older copy is left "
            + "where it is. Your images are not touched."));
        const answer = await confirm.choose({
            title: "Tidy up the older folder?",
            body: [
                "The website used to keep projects one folder too deep, where the desktop app "
                + "lists them apart. Tidy up moves them up one level, into the workspace both "
                + "apps use:",
            ],
            content,
            choices: [{ value: "tidy", label: "Move them", kind: "primary", focus: true }],
            close: true,
        });
        if (answer !== "tidy") return;
        const done = await this.change("POST", "settings/locations/tidy", { id: location.id },
                                       button, "Moving…");
        if (!done || !done.tidied) return;
        const moved = done.tidied.moved || [];
        const pyramids = moved.filter((name) => name.startsWith("pyramids/")).length;
        const where = done.tidied.location ? done.tidied.location.label : parentOf(moves[0].to);
        const parts = [moved.includes("projects") ? "the projects" : null,
                       pyramids ? (pyramids === 1 ? "1 pyramid" : `${pyramids} pyramids`) : null]
            .filter(Boolean);
        const left = done.tidied.left || [];
        this.say(`Moved ${parts.length ? parts.join(" and ") : "everything"} into ${where}.`
                 + (left.length ? ` Left where they were: ${left.join(", ")}.` : ""));
    };

    LocationsSection.prototype.add = async function () {
        const input = el("settings_location_path");
        const wanted = input ? input.value.trim() : "";
        if (this.where === "remote") return;
        if (!wanted) {
            this.fail("Enter the path of a workspace folder, or use Browse to pick one.", "form");
            return;
        }
        const answer = await this.change("POST", "settings/locations", { path: wanted },
                                         el("settings_location_add"), "Adding…", "form");
        if (!answer || !answer.location) return;
        if (input) input.value = "";
        show(el("settings_location_form"), false);
        el("settings_location_open")?.setAttribute("aria-expanded", "false");
        const count = projectCount(answer.location.project_count);
        this.say(`Added ${answer.location.label}${count ? `: ${count.toLowerCase()}` : ""}.`);
    };

    //: A plain sentence under the list: what was done, or why a greyed
    //: button is greyed.
    LocationsSection.prototype.say = function (message, tone) {
        this.clear();
        const box = el("settings_locations_message");
        if (box) box.dataset.tone = tone || "done";
        text(el("settings_locations_message_body"), message);
        show(box, Boolean(message));
    };

    //: A refusal, as the route wrote it: under the list, or under the add
    //: form's field when it is about what was typed there (`where` "form").
    LocationsSection.prototype.fail = function (message, where) {
        this.clear();
        const id = where === "form" ? "settings_location_error" : "settings_locations_error";
        text(el(`${id}_body`), message);
        show(el(id), true);
        return null;
    };

    LocationsSection.prototype.clear = function () {
        ["settings_locations_message", "settings_locations_error", "settings_location_error"]
            .forEach((id) => show(el(id), false));
    };

    // -- the data nodes section ------------------------------------------

    /**
     * The address book of machines this Plexora reads data from.
     *
     * Deliberately thin. Which resource a project reads from which node is a
     * question about that project and is asked on its own Edit page; this only
     * knows how to reach a node and whether it answers right now.
     *
     * Reachability is reported per node rather than as one status, because the
     * situation this whole feature exists for is precisely the one where some
     * of them are asleep: a laptop that closed its lid does not make the
     * cluster unreachable, and a list that said so would be wrong about the
     * only thing it is for.
     */
    function NodesSection() {}

    NodesSection.prototype.start = function () {
        const add = el("settings_node_add");
        if (add) add.addEventListener("click", () => this.add());
        // The website: a node started on a server and paired with this
        // browser (services/handoff.js asks for the link it printed).
        const pair = el("settings_node_pair");
        if (pair) pair.addEventListener("click", () => window.PlexoraWebHandoff?.pairNode());
        // A node paired while this list is on screen joins it. One listener
        // for the window, whichever section is current: the app's router
        // mounts this page again without a new document.
        NodesSection.current = this;
        if (!NodesSection.hooked) {
            NodesSection.hooked = true;
            window.addEventListener("plexora:node-paired", () => {
                if (NodesSection.current && el("settings_nodes_list")) NodesSection.current.refresh();
            });
        }
        // Enter in any field submits, because a four-field form where the
        // keyboard does nothing is a form people distrust.
        ["settings_node_name", "settings_node_endpoint",
         "settings_node_token", "settings_node_browser"].forEach((id) => {
            const input = el(id);
            if (input) {
                input.addEventListener("keydown", (event) => {
                    if (event.key === "Enter") this.add();
                });
            }
        });
        this.refresh();
    };

    NodesSection.prototype.refresh = function () {
        return getJson("/settings/nodes").then((body) => this.render(body.nodes || []));
    };

    NodesSection.prototype.render = function (nodes) {
        const list = el("settings_nodes_list");
        if (!list) return;
        list.textContent = "";
        if (!nodes.length) {
            const empty = document.createElement("div");
            empty.className = "settings-meta";
            empty.textContent = window.PlexoraBackend?.kind === "browser"
                ? "No nodes paired with this browser yet."
                : "No data nodes yet. Every project reads from this machine.";
            list.appendChild(empty);
            return;
        }
        nodes.forEach((node) => list.appendChild(this.card(node)));
    };

    NodesSection.prototype.card = function (node) {
        const card = document.createElement("div");
        card.className = "settings-card settings-node-card";

        const head = document.createElement("div");
        head.className = "settings-node-head";
        const name = document.createElement("div");
        name.className = "settings-field-label";
        name.textContent = node.name;
        head.appendChild(name);

        const state = document.createElement("span");
        state.className = "settings-node-state "
            + (node.reachable ? "is-reachable" : "is-unreachable");
        state.textContent = node.reachable ? "Reachable" : "Not answering";
        head.appendChild(state);
        card.appendChild(head);

        const address = document.createElement("div");
        address.className = "settings-path";
        address.textContent = node.endpoint;
        card.appendChild(address);

        if (node.browser_endpoint) {
            const browser = document.createElement("div");
            browser.className = "settings-meta";
            browser.textContent = "Browser reaches it at " + node.browser_endpoint;
            card.appendChild(browser);
        }

        const detail = document.createElement("div");
        detail.className = "settings-meta";
        if (node.reachable) {
            // What it is serving, because "reachable" alone does not tell you
            // whether the resource your project points at is still there.
            detail.textContent = node.resources.length
                ? node.resources.map((r) => r.kind + " " + r.id).join(" · ")
                : "Serving nothing.";
        } else {
            detail.textContent = node.error || "No answer.";
        }
        card.appendChild(detail);

        // A node a saved connection set up gets a new port and a new token
        // every session, so its address is not a thing to repair by hand --
        // reconnecting is what fixes it, and saying so is the difference
        // between a stale entry and a confusing one.
        if (node.managed_by) {
            const managed = document.createElement("div");
            managed.className = "settings-meta";
            managed.textContent = "Set up automatically by the saved server "
                + "“" + String(node.managed_by).replace(/^connect:/, "") + "”. "
                + "Reconnect it under Remote servers rather than editing it here.";
            card.appendChild(managed);
        }

        const actions = document.createElement("div");
        actions.className = "settings-actions";
        const forget = document.createElement("button");
        forget.type = "button";
        forget.className = "btn btn-outline-light";
        forget.textContent = "Forget";
        forget.addEventListener("click", () => this.forget(node.name));
        actions.appendChild(forget);
        card.appendChild(actions);
        return card;
    };

    NodesSection.prototype.add = function () {
        show(el("settings_node_error"), false);
        const body = {
            name: (el("settings_node_name") || {}).value || "",
            endpoint: (el("settings_node_endpoint") || {}).value || "",
            token: (el("settings_node_token") || {}).value || "",
            browser_endpoint: (el("settings_node_browser") || {}).value || "",
        };
        const button = el("settings_node_add");
        if (button) button.disabled = true;
        return postJson("/settings/nodes", body)
            .then((answer) => {
                if (answer.error) {
                    text(el("settings_node_error_body"), answer.error);
                    show(el("settings_node_error"), true);
                    return;
                }
                ["settings_node_name", "settings_node_endpoint",
                 "settings_node_token", "settings_node_browser"].forEach((id) => {
                    const input = el(id);
                    if (input) input.value = "";
                });
                return this.refresh();
            })
            .finally(() => {
                if (button) button.disabled = false;
            });
    };

    NodesSection.prototype.forget = function (name) {
        return fetch(plexoraUrl("/settings/nodes/" + encodeURIComponent(name)),
                     { method: "DELETE" })
            .then(readJson)
            .then(() => this.refresh());
    };

    // -- web data ----------------------------------------------------------

    /** Bytes as something a person reads at a glance. Its own copy rather
     *  than a shared util -- explorerTypes.js's `readableSize` does the same
     *  thing for the same reason in a different dialog. */
    function humanBytes(value) {
        const units = ["B", "KB", "MB", "GB", "TB"];
        let n = Number(value) || 0;
        let unit = 0;
        while (n >= 1024 && unit < units.length - 1) {
            n /= 1024;
            unit += 1;
        }
        return `${unit === 0 ? n : n.toFixed(1)} ${units[unit]}`;
    }

    /** "3 hours ago" -- the same words openProjectPage.js's project cards
     *  use, for the same reason. */
    function relativeTime(iso) {
        if (!iso) return "";
        const then = new Date(iso).getTime();
        if (Number.isNaN(then)) return "";
        const diffSec = Math.round((Date.now() - then) / 1000);
        if (diffSec < 60) return "just now";
        const diffMin = Math.round(diffSec / 60);
        if (diffMin < 60) return diffMin + (diffMin === 1 ? " minute ago" : " minutes ago");
        const diffHour = Math.round(diffMin / 60);
        if (diffHour < 24) return diffHour + (diffHour === 1 ? " hour ago" : " hours ago");
        const diffDay = Math.round(diffHour / 24);
        return diffDay + (diffDay === 1 ? " day ago" : " days ago");
    }

    /**
     * The chunk cache behind an image opened from a web address: where it is,
     * its budget and usage, every store filling it, and the address book of
     * per-bucket options a private one needs. See
     * server/models/remote_sources.py, which this renders and nothing more --
     * every number and every row is exactly what `GET /settings/webdata`
     * already said.
     *
     * Polls that same route every two seconds, but only while a pin ("Keep
     * offline") job is actually running AND this tab is the one showing --
     * `schedule` re-checks both on every tick, and the rail's own click
     * refreshes at once rather than waiting out whatever was left running
     * from a visit five minutes ago.
     */
    function WebDataSection() {
        this.polling = null;
        // How many store cards are drawn. Kept across refreshes, so the poll
        // that runs while a store fills does not fold a list somebody opened.
        this.storesShown = STORES_SHOWN;
    }

    /** Store cards drawn before "Show more", and how many each press adds. A
     *  cache that has been used for a while holds dozens; the most recently
     *  opened (the server's order) are the ones anybody comes here about. */
    const STORES_SHOWN = 3;
    const STORES_MORE = 10;

    WebDataSection.prototype.start = function () {
        const budgetSave = el("settings_webdata_budget_save");
        if (budgetSave) budgetSave.addEventListener("click", () => this.saveBudget());
        const budgetInput = el("settings_webdata_budget");
        if (budgetInput) {
            budgetInput.addEventListener("keydown", (event) => {
                if (event.key === "Enter") this.saveBudget();
            });
        }
        const clear = el("settings_webdata_clear");
        if (clear) clear.addEventListener("click", () => this.clearAll());
        const optSave = el("settings_webdata_opt_save");
        if (optSave) optSave.addEventListener("click", () => this.saveOption());
        const anonBox = el("settings_webdata_opt_anon");
        const profileBox = el("settings_webdata_opt_profile");
        if (anonBox && profileBox) {
            const sync = () => { profileBox.disabled = anonBox.checked; };
            anonBox.addEventListener("change", sync);
            sync();
        }
        // Clicking back into this tab is worth an immediate refresh rather
        // than waiting for whatever poll interval was left running -- the
        // numbers may be minutes stale by the time somebody returns to it.
        // Guarded: the page's DOM probes stand up a document with only the
        // lookups the other sections use, and this refresh is a nicety.
        this.tab = typeof document.querySelector === "function"
            ? document.querySelector('.settings-tab[data-section="webdata"]') : null;
        this.onTabClick = () => this.refresh();
        if (this.tab) this.tab.addEventListener("click", this.onTabClick);
        this.refresh();
    };

    WebDataSection.prototype.stop = function () {
        window.clearTimeout(this.polling);
        this.polling = null;
        if (this.tab && this.onTabClick) this.tab.removeEventListener("click", this.onTabClick);
    };

    WebDataSection.prototype.isVisible = function () {
        const panel = el("settings_panel_webdata");
        return Boolean(panel) && panel.classList.contains("is-active");
    };

    WebDataSection.prototype.refresh = function () {
        return getJson("settings/webdata").then((state) => {
            if (state.error) return this.fail(state.error);
            this.render(state);
            this.schedule(state);
            return state;
        });
    };

    /** Re-poll in 2s, but only while a store is actually filling and this tab
     *  is the one on screen -- checked again on every tick, so a job that
     *  finishes, or a tab that is switched away from, stops it rather than
     *  waiting for the next visit to notice. */
    WebDataSection.prototype.schedule = function (state) {
        window.clearTimeout(this.polling);
        this.polling = null;
        const pending = (state.stores || []).some(
            (row) => row.job && row.job.status === "pending");
        if (!pending || !this.isVisible()) return;
        this.polling = window.setTimeout(() => this.refresh(), 2000);
    };

    WebDataSection.prototype.render = function (state) {
        text(el("settings_webdata_path"), state.cache_dir);

        const locked = Boolean(state.env_override);
        show(el("settings_webdata_env_lock"), locked);
        if (locked) {
            // The literal name of the environment variable
            // (paths.ENV_REMOTE_CACHE_BYTES on the server) -- there is no
            // route that hands this string back, and it never changes.
            text(el("settings_webdata_env_body"),
                 "PLEXORA_REMOTE_CACHE_BYTES is set for this server and "
                 + "overrides the budget below.");
        }
        const budgetInput = el("settings_webdata_budget");
        if (budgetInput) {
            budgetInput.disabled = locked;
            // Never overwritten while it has the keyboard: a number typed in
            // and not yet saved is the one thing a poll-driven refresh must
            // not silently replace.
            if (document.activeElement !== budgetInput) {
                // To the hundredth: the budget is kept in bytes, so a typed
                // 2.35 is stored as 2.35 and must not come back as 2.4.
                const gb = (state.budget_bytes || 0) / (1024 ** 3);
                budgetInput.value = Math.round(gb * 100) / 100;
            }
        }
        const budgetSave = el("settings_webdata_budget_save");
        if (budgetSave) budgetSave.disabled = locked;

        this.renderMeter(state);
        this.renderUnsupported(state.support || {});
        this.renderStores(state.stores || []);
        this.renderOptions(state.options || []);
    };

    WebDataSection.prototype.renderMeter = function (state) {
        const budget = Math.max(1, state.budget_bytes || 1);
        const used = Math.min(state.used_bytes || 0, budget);
        const pinned = Math.min(state.pinned_bytes || 0, used);
        const usedFill = el("settings_webdata_meter_used");
        const pinnedFill = el("settings_webdata_meter_pinned");
        if (usedFill) usedFill.style.width = ((used / budget) * 100) + "%";
        if (pinnedFill) pinnedFill.style.width = ((pinned / budget) * 100) + "%";
        text(el("settings_webdata_meter_label"),
             humanBytes(state.used_bytes) + " of " + humanBytes(state.budget_bytes)
             + " used" + (state.pinned_bytes
                 ? " · " + humanBytes(state.pinned_bytes) + " kept offline" : ""));
    };

    WebDataSection.prototype.renderUnsupported = function (support) {
        const missing = [];
        if (support.gs === false) missing.push("gs://");
        if (support.az === false) missing.push("az://");
        const box = el("settings_webdata_unsupported");
        show(box, missing.length > 0);
        if (missing.length) {
            text(el("settings_webdata_unsupported_schemes"), missing.join(" and "));
        }
    };

    WebDataSection.prototype.renderStores = function (stores) {
        const list = el("settings_webdata_stores");
        if (!list) return;
        list.textContent = "";
        if (!stores.length) {
            const empty = document.createElement("div");
            empty.className = "settings-meta";
            // Also what a cleared cache looks like: the server leaves out a
            // store with nothing in it.
            empty.textContent = "Nothing cached. It fills when a project opens "
                + "an image from a web address.";
            list.appendChild(empty);
            return;
        }
        const shown = Math.min(this.storesShown, stores.length);
        stores.slice(0, shown).forEach((row) => list.appendChild(this.storeCard(row)));
        if (stores.length <= STORES_SHOWN) return;

        const more = document.createElement("div");
        more.className = "settings-webdata-stores-more";
        const count = document.createElement("span");
        count.className = "settings-meta";
        count.textContent = `${shown} of ${stores.length}`;
        more.appendChild(count);
        const hidden = stores.length - shown;
        if (hidden > 0) {
            const next = Math.min(STORES_MORE, hidden);
            const showMore = document.createElement("button");
            showMore.type = "button";
            showMore.className = "btn btn-outline-light";
            showMore.textContent = `Show ${next} more`;
            showMore.addEventListener("click", () => {
                this.storesShown = shown + next;
                this.renderStores(stores);
            });
            more.appendChild(showMore);
        }
        if (shown > STORES_SHOWN) {
            const fewer = document.createElement("button");
            fewer.type = "button";
            fewer.className = "btn btn-outline-light";
            fewer.textContent = "Show fewer";
            fewer.addEventListener("click", () => {
                this.storesShown = STORES_SHOWN;
                this.renderStores(stores);
            });
            more.appendChild(fewer);
        }
        list.appendChild(more);
    };

    WebDataSection.prototype.storeCard = function (row) {
        const card = document.createElement("div");
        card.className = "settings-card settings-webdata-store-card";

        const head = document.createElement("div");
        head.className = "settings-node-head";
        const name = document.createElement("div");
        name.className = "settings-field-label";
        // "orphaned" is a store whose bytes survived a rebuilt cache index
        // without anything saying which address they came from -- see
        // CacheIndex.reconcile. Otherwise the store's own name, with the full
        // address on the line below.
        name.textContent = row.orphaned ? "Unknown store (recovered)"
            : (window.PlexoraLocators && row.url
                ? window.PlexoraLocators.urlName(row.url) : (row.url || row.id));
        head.appendChild(name);
        if (row.pinned) {
            const badge = document.createElement("span");
            badge.className = "settings-node-state is-reachable";
            badge.textContent = "Kept offline";
            head.appendChild(badge);
        }
        card.appendChild(head);

        if (row.url && !row.orphaned) {
            const path = document.createElement("div");
            path.className = "settings-path";
            path.textContent = row.url;
            card.appendChild(path);
        }

        const meta = document.createElement("div");
        meta.className = "settings-meta";
        const bits = [humanBytes(row.bytes) + " · " + row.entries
                      + (row.entries === 1 ? " object" : " objects")];
        if (row.projects && row.projects.length) {
            bits.push("used by " + row.projects.join(", "));
        }
        // Seconds since the epoch, as Python's time.time() records it.
        if (row.last_opened_at) bits.push("opened " + relativeTime(row.last_opened_at * 1000));
        meta.textContent = bits.join(" · ");
        card.appendChild(meta);

        const job = row.job;
        if (job && job.status === "pending") {
            const track = document.createElement("div");
            track.className = "settings-progress-track";
            const fill = document.createElement("div");
            fill.className = "settings-progress-fill";
            fill.style.width = Math.round(job.progress || 0) + "%";
            track.appendChild(fill);
            card.appendChild(track);
            const stage = document.createElement("div");
            stage.className = "settings-meta";
            stage.textContent = job.stage_label || job.message || "Working…";
            card.appendChild(stage);
        } else if (job && job.status === "failed") {
            const err = document.createElement("div");
            err.className = "settings-notice settings-notice-error";
            const icon = document.createElement("span");
            icon.className = "fas fa-triangle-exclamation";
            icon.setAttribute("aria-hidden", "true");
            err.appendChild(icon);
            const body = document.createElement("div");
            body.className = "settings-notice-body";
            body.textContent = job.error || job.message || "That did not finish.";
            err.appendChild(body);
            card.appendChild(err);
        }

        const actions = document.createElement("div");
        actions.className = "settings-actions";
        // Pinning needs the store's own web address (the server asks for one
        // by name -- see settings_webdata_pin), which an orphaned store by
        // definition does not have any more. Unpinning takes an id too, so a
        // store that was pinned before it lost its project can still be taken
        // out of the exempt set.
        if (row.url || row.pinned) {
            const pinning = Boolean(job && job.status === "pending" && !row.pinned);
            const pin = document.createElement("button");
            pin.type = "button";
            pin.className = "btn btn-outline-light";
            pin.textContent = row.pinned ? "Stop keeping offline"
                              : pinning ? "Keeping offline…" : "Keep offline";
            pin.disabled = pinning;
            pin.addEventListener("click", () => (row.pinned ? this.unpin(row) : this.pin(row, card)));
            actions.appendChild(pin);
        }

        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "btn btn-outline-light";
        remove.textContent = "Remove";
        remove.addEventListener("click", () => this.remove(row));
        actions.appendChild(remove);
        card.appendChild(actions);

        // Pin's own 409 (over budget) names the estimate in its message
        // already -- see remote_sources.OverBudget -- so this only has to
        // show the sentence somewhere.
        const pinError = document.createElement("div");
        pinError.className = "settings-notice settings-notice-error";
        pinError.hidden = true;
        const pinErrorBody = document.createElement("div");
        pinErrorBody.className = "settings-notice-body";
        pinError.appendChild(pinErrorBody);
        card.appendChild(pinError);
        card._pinError = pinError;
        card._pinErrorBody = pinErrorBody;

        return card;
    };

    WebDataSection.prototype.pin = function (row, card) {
        if (card && card._pinError) card._pinError.hidden = true;
        return postJson("settings/webdata/pin", { source: row.url || row.id })
            .then((result) => {
                if (result.error) {
                    if (card && card._pinErrorBody) card._pinErrorBody.textContent = result.error;
                    if (card && card._pinError) card._pinError.hidden = false;
                    return;
                }
                return this.refresh();
            });
    };

    WebDataSection.prototype.unpin = function (row) {
        return postJson("settings/webdata/unpin", { source: row.url || row.id })
            .then(() => this.refresh());
    };

    WebDataSection.prototype.remove = async function (row) {
        const label = row.orphaned ? "this recovered store" : `“${row.url}”`;
        const asked = await window.PlexoraConfirm.fromText(
            `Remove ${label} from the cache?\n\nThis only deletes the LOCAL `
            + "copy of its bytes -- wherever the image actually lives is "
            + "untouched, and a project that reads it fetches it again the "
            + "next time it is opened.", { confirm: "Remove" });
        if (!asked) return;
        return fetch(plexoraUrl("settings/webdata/sources/" + encodeURIComponent(row.id)),
                     { method: "DELETE" })
            .then(readJson)
            .then(() => this.refresh());
    };

    WebDataSection.prototype.saveBudget = function () {
        const input = el("settings_webdata_budget");
        const gb = input ? parseFloat(input.value) : NaN;
        const errorBox = el("settings_webdata_budget_error");
        show(errorBox, false);
        if (!Number.isFinite(gb) || gb <= 0) {
            text(el("settings_webdata_budget_error_body"), "Give the budget in gigabytes.");
            show(errorBox, true);
            return Promise.resolve();
        }
        const save = el("settings_webdata_budget_save");
        if (save) save.disabled = true;
        return postJson("settings/webdata", { budget_gb: gb })
            .then((result) => {
                if (!result.ok) {
                    text(el("settings_webdata_budget_error_body"),
                         result.error || "Could not save that.");
                    show(errorBox, true);
                    return;
                }
                this.render(result);
            })
            .finally(() => { if (save) save.disabled = false; });
    };

    WebDataSection.prototype.clearAll = async function () {
        const asked = await window.PlexoraConfirm.fromText(
            "Clear the whole web data cache?\n\nEvery image opened from a web "
            + "address is fetched again the next time it is viewed. A store "
            + "kept offline is cleared too, and is no longer kept offline "
            + "afterwards.", { confirm: "Clear cache" });
        if (!asked) return;
        return postJson("settings/webdata/clear", {}).then(() => this.refresh());
    };

    WebDataSection.prototype.renderOptions = function (options) {
        const list = el("settings_webdata_options_list");
        if (!list) return;
        list.textContent = "";
        if (!options.length) {
            const empty = document.createElement("div");
            empty.className = "settings-meta";
            empty.textContent = "No saved options yet.";
            list.appendChild(empty);
            return;
        }
        options.forEach((option) => list.appendChild(this.optionCard(option)));
    };

    WebDataSection.prototype.optionCard = function (option) {
        const card = document.createElement("div");
        card.className = "settings-card settings-webdata-option-card";

        const head = document.createElement("div");
        head.className = "settings-node-head";
        const prefix = document.createElement("div");
        prefix.className = "settings-path";
        prefix.textContent = option.prefix;
        head.appendChild(prefix);
        const del = document.createElement("button");
        del.type = "button";
        del.className = "settings-icon-button is-danger";
        del.title = "Delete";
        del.setAttribute("aria-label", "Delete");
        del.innerHTML = '<span class="fas fa-trash" aria-hidden="true"></span>';
        del.addEventListener("click", () => this.deleteOption(option.prefix));
        head.appendChild(del);
        card.appendChild(head);

        // Absent means it was never set, which reads the same as ticked --
        // see the import dialog's own callout, which defaults the same way.
        const bits = [option.anon === false ? "Uses a credential" : "Anonymous"];
        if (option.endpoint_url) bits.push(option.endpoint_url);
        if (option.profile) bits.push("profile " + option.profile);
        if (option.region) bits.push(option.region);
        const meta = document.createElement("div");
        meta.className = "settings-meta";
        meta.textContent = bits.join(" · ");
        card.appendChild(meta);
        return card;
    };

    WebDataSection.prototype.saveOption = function () {
        const prefix = (el("settings_webdata_opt_prefix") || {}).value || "";
        const errorBox = el("settings_webdata_opt_error");
        show(errorBox, false);
        const body = {
            prefix: prefix.trim(),
            endpoint_url: (el("settings_webdata_opt_endpoint") || {}).value || "",
            anon: Boolean((el("settings_webdata_opt_anon") || {}).checked),
            profile: (el("settings_webdata_opt_profile") || {}).value || "",
            region: (el("settings_webdata_opt_region") || {}).value || "",
        };
        const save = el("settings_webdata_opt_save");
        if (save) save.disabled = true;
        return postJson("settings/webdata/options", body)
            .then((result) => {
                if (!result.ok) {
                    text(el("settings_webdata_opt_error_body"), result.error || "Could not save that.");
                    show(errorBox, true);
                    return;
                }
                ["settings_webdata_opt_prefix", "settings_webdata_opt_endpoint",
                 "settings_webdata_opt_profile", "settings_webdata_opt_region"].forEach((id) => {
                    const input = el(id);
                    if (input) input.value = "";
                });
                const anonBox = el("settings_webdata_opt_anon");
                if (anonBox) anonBox.checked = true;
                this.renderOptions(result.options || []);
            })
            .finally(() => { if (save) save.disabled = false; });
    };

    WebDataSection.prototype.deleteOption = function (prefix) {
        return fetch(plexoraUrl("settings/webdata/options"), {
            method: "DELETE",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ prefix }),
        }).then(readJson).then((result) => this.renderOptions(result.options || []));
    };

    /** No dedicated error slot for a failed read of the whole panel -- reuse
     *  the budget card's, which is the first thing here a broken read would
     *  otherwise leave looking merely empty. */
    WebDataSection.prototype.fail = function (message) {
        text(el("settings_webdata_budget_error_body"), message);
        show(el("settings_webdata_budget_error"), true);
    };

    // -- remote servers --------------------------------------------------

    /**
     * Whether this connection has something to disconnect.
     *
     * Not the same as "still happening": a connected session is at rest and
     * polling it changes nothing, but its button still has to say Disconnect.
     * Which states are which is `PlexoraRemotes`'s to know -- this page used to
     * keep its own copy of the list and its own timer, and drifted.
     */
    function isLive(state) {
        return state === "connected" || window.PlexoraRemotes.isOpening(state);
    }

    /**
     * Saved servers, and the connections they are currently running.
     *
     * The whole point of the section is that a user should not have to hold an
     * ssh command in their head, so the card is written to answer the two
     * questions they actually have while it is slow -- what is it doing, and
     * is that normal -- with a sentence rather than a spinner. "Waiting for
     * the scheduler" is not a failure and reads as one when it is unlabelled.
     *
     * Progress is polled rather than pushed, because the thing being watched
     * is a subprocess on this machine rather than an event stream -- but the
     * polling is not done here. `services/remoteState.js` owns it for every
     * surface at once, and this section is one of its subscribers: an `active`
     * one, because a Settings page somebody is looking at is exactly the case
     * where a settled connection still has to be re-read when another tab acts
     * on it.
     */
    function RemotesSection() {
        this.watching = null;
        //: One card per saved server, built once and repainted. Rebuilding
        //: them on every poll is what made the connection log unreadable: the
        //: pane was a NEW element once a second, so it started at the top once
        //: a second, which is exactly when there is something in it worth
        //: reading. It also blurred whichever button had the focus and ate a
        //: half-typed password, both of which needed hand-written workarounds
        //: that this removes rather than improves.
        this.cards = {};
        //: The names, in order, as last appended. Order is only re-applied
        //: when the SET changes: moving a node within the DOM re-attaches it,
        //: and a re-attached element loses its scroll position.
        this.order = "";
        //: Which logs are expanded, by name. Kept here rather than read off
        //: the <details>, because this is also what decides which connections
        //: are worth pulling the deep 200-line tail for.
        this.openLogs = {};
    }

    RemotesSection.prototype.start = function () {
        this.drawCatalogue();
        this.watching = window.PlexoraRemotes.subscribe(
            (snapshot) => this.render(snapshot), {
                active: true,
                // A function, not a fixed spec: which log is open changes as
                // the user opens and closes them, and re-subscribing on every
                // toggle would tear down the subscription in order to preserve
                // the one thing being preserved.
                focus: () => Object.keys(this.openLogs)
                    .filter((name) => this.openLogs[name])
                    .map((name) => ({ name: name,
                                      kind: window.PlexoraRemotes.KIND_NODE })),
            });
    };

    RemotesSection.prototype.stop = function () {
        if (this.watching) this.watching();
        this.watching = null;
        // A start or stop's recheck asks Google again in 45 s: not for a page
        // that has gone.
        Object.values(this.cards || {}).forEach((card) => {
            if (card.vmRecheck) window.clearTimeout(card.vmRecheck);
            card.vmRecheck = null;
        });
    };

    RemotesSection.prototype.refresh = function () {
        return window.PlexoraRemotes.refresh();
    };

    RemotesSection.prototype.render = function (snapshot) {
        const list = el("settings_remotes_list");
        if (!list) return;
        const entries = snapshot.entries || [];

        if (!entries.length) {
            this.cards = {};
            this.order = "";
            const empty = document.createElement("div");
            empty.className = "settings-meta";
            empty.textContent = "No servers saved yet. Start from one of "
                + "the machines below.";
            list.replaceChildren(empty);
            return;
        }

        // The saved record as well as the merged entry: the entry says what the
        // connection is doing, and Edit needs the profile's own fields.
        const saved = {};
        (snapshot.remotes || []).forEach((remote) => {
            saved[remote.name] = remote;
        });
        entries.forEach((entry) => {
            if (!this.cards[entry.name]) {
                this.cards[entry.name] = this.buildCard(entry.name);
            }
            this.paintCard(this.cards[entry.name], entry,
                           saved[entry.name] || {});
        });
        Object.keys(this.cards).forEach((name) => {
            if (!entries.some((entry) => entry.name === name)) {
                delete this.cards[name];
                delete this.openLogs[name];
            }
        });

        // Only when the set changed. Re-appending a node that is already in
        // place still detaches and re-attaches it, and an element that has
        // been re-attached has forgotten where it was scrolled to.
        // JSON rather than a join: a saved name may contain a space, and
        // ["a b"] and ["a", "b"] joining to the same string would mean a
        // renamed pair of servers kept the old order.
        const order = JSON.stringify(entries.map((entry) => entry.name));
        if (order !== this.order) {
            this.order = order;
            list.replaceChildren(
                ...entries.map((entry) => this.cards[entry.name].root));
        }
    };

    /**
     * The parts of one server's card, built once.
     *
     * Everything that changes is a text or a class on one of these; nothing
     * here is created again while the card is on screen. That is what lets the
     * log keep its scroll position, the password box keep what is typed in it,
     * and a focused button stay focused through a connection that updates once
     * a second for a quarter of an hour.
     */
    RemotesSection.prototype.buildCard = function (name) {
        const root = document.createElement("div");
        root.className = "settings-card settings-remote-card";

        // Which kind of machine, in two or three words. NOT the address:
        // see paintCard for what moved to the tooltip and why.
        const description = document.createElement("div");
        description.className = "settings-meta settings-remote-description";

        const phase = document.createElement("div");
        phase.className = "settings-meta";
        phase.hidden = true;

        // Only ever shown for a connection running inside a scheduled job --
        // see paintCard. A login-node connection has no clock, and a row that
        // said "unlimited" would be inventing a fact about somebody's site.
        // It is the last row this card has that is about the CONNECTION
        // rather than about the machine, and it is here because a job that is
        // about to end is a thing you have to be told without asking.
        const clock = document.createElement("div");
        clock.className = "settings-meta settings-remote-clock";
        clock.hidden = true;

        const error = document.createElement("div");
        error.className = "settings-notice settings-notice-error";
        error.setAttribute("role", "alert");
        error.hidden = true;

        // What a VM button just did, kept OUT of `error` on purpose: this card
        // is repainted on every poll, and a message written into the slot the
        // connection's own error lives in would be wiped a second later by a
        // repaint that had nothing to say.
        const notice = document.createElement("div");
        notice.className = "settings-notice";
        notice.setAttribute("role", "status");
        notice.hidden = true;

        // "You called this Windows; it answered as Linux." A notice rather
        // than an error, and separate from `error` for the same reason
        // `notice` is: the connection this is about SUCCEEDED, so writing it
        // into the slot a failure lives in would read as one.
        const osNote = document.createElement("div");
        osNote.className = "settings-notice";
        osNote.setAttribute("role", "status");
        osNote.hidden = true;

        const promptSlot = document.createElement("div");

        const card = { root, description, phase, clock,
                       osNote, error, notice, promptSlot, name: name,
                       drawnPrompt: null };
        root.append(this.buildHead(card), description, phase,
                    clock, osNote, error, notice, promptSlot,
                    this.buildLog(card), this.buildActions(card));
        return card;
    };

    /**
     * The name, the two things you can do TO this saved server, and a dot.
     *
     * Edit and Delete are icons rather than buttons because they are not what
     * this card is for: it is a status board and a Connect button, and two
     * more full-width buttons underneath the one that matters is how a card
     * stops having a primary action. They keep their words on `title` and
     * `aria-label`, which is where a tooltip and a screen reader both look --
     * an icon with neither is a control nobody can name.
     *
     * The dot carries no text of its own. It shares the `settings-node-state`
     * classes with every other machine on this page, so the colour has one
     * definition, and the word ("Connected", "Needs your password") is on its
     * label; the states that actually need reading -- a prompt, a failure --
     * put their own sentence on the card underneath.
     */
    RemotesSection.prototype.buildHead = function (card) {
        const head = document.createElement("div");
        head.className = "settings-remote-head";

        const title = document.createElement("div");
        title.className = "settings-field-label settings-remote-name";
        title.textContent = card.name;
        // The whole of it, for the name too long for a third of a column.
        title.title = card.name;

        const tools = document.createElement("div");
        tools.className = "settings-remote-tools";

        const chip = document.createElement("span");
        chip.className = "settings-node-state settings-remote-dot";
        chip.setAttribute("role", "img");

        tools.append(
            iconButton("fa-pencil", "Edit",
                       () => this.edit(card.remote)),
            // Marked destructive, and only on hover: the two icons sit eight
            // pixels apart and look alike until one of them is pointed at,
            // which is exactly the moment the difference matters.
            iconButton("fa-trash", "Delete",
                       () => this.forget(card.name, card), "is-danger"),
            chip);

        card.chip = chip;
        head.append(title, tools);
        return head;
    };

    /**
     * A control that is an icon and a tooltip and nothing else.
     *
     * `title` and `aria-label` both, deliberately: a tooltip is not an
     * accessible name and a name is not a tooltip, and this control has no
     * text for either to fall back on.
     */
    function iconButton(icon, label, onClick, tone) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "settings-icon-button" + (tone ? " " + tone : "");
        btn.title = label;
        btn.setAttribute("aria-label", label);
        const glyph = document.createElement("span");
        glyph.className = "fas " + icon;
        glyph.setAttribute("aria-hidden", "true");
        btn.append(glyph);
        btn.addEventListener("click", onClick);
        return btn;
    }

    RemotesSection.prototype.paintCard = function (card, entry, remote) {
        card.remote = remote;
        // The NODE half. Connecting from this page opens a data node on that
        // machine and leaves Plexora here -- see connect() for why there is no
        // longer a second kind of connection to choose between.
        const half = entry.node;
        // A files-only server is up when its SFTP connection is, and has no
        // node to be up as.
        const up = Boolean(half.node) || Boolean(half.files);
        const live = up || isLive(half.state);
        const state = up ? "connected" : half.state;

        const word = window.PlexoraRemotes.label(state);
        card.chip.className =
            "settings-node-state settings-remote-dot is-" + state;
        card.chip.title = word;
        card.chip.setAttribute("aria-label", word);

        card.gcloud = entry.gcloud || null;

        // Which kind of machine, in the recipe's own two or three words --
        // "Slurm compute cluster", "Google Cloud VM" -- and nothing else.
        //
        // What stood here, at various times, was the address, the machine
        // type, the bucket, the operating system, the environment pip writes
        // to, what becomes of the VM at the end and what the connection is
        // serving files as. Every one of those is configuration, and a card
        // is not where configuration is read: by the time a profile is saved,
        // the person looking at it chose all of that months ago and wants to
        // know which machine this is and whether it is up. They are asked for,
        // and shown again, on the form behind the pencil.
        //
        // The tooltip is the same sentence, not a longer one: the line is
        // clamped to two, so a description that does not fit is still
        // readable, and hovering a card is not a way to see round the back
        // of it.
        const says = entry.description || entry.detail || "";
        card.description.textContent = says;
        card.description.title = says;

        card.phase.textContent = half.phase || "";
        card.phase.hidden = !half.phase;

        // The machine's own answer, when it contradicts what this profile
        // says. Shown on a connection that is up, because that is when it can
        // be known -- and worth showing then rather than at the next failure,
        // which is where it would otherwise surface.
        const wrongOs = half.osMismatch;
        card.osNote.hidden = !wrongOs;
        if (wrongOs) {
            card.osNote.textContent =
                "This says " + (OS_WORDS[wrongOs.expected] || wrongOs.expected)
                + ", but the machine reports "
                + (OS_WORDS[wrongOs.found] || wrongOs.found)
                + ". The connection is fine; edit this server and set its "
                + "operating system so the next one is built for the right "
                + "shell.";
        }

        // How long the job has left. This card is repainted on every poll and
        // the page polls once a second while it is open, so the number moves
        // without a timer of its own -- `remaining()` interpolates the rest.
        const left = window.PlexoraRemotes.remaining(entry);
        card.clock.hidden = left === null;
        card.clock.classList.toggle(
            "is-urgent",
            left !== null && left <= window.PlexoraRemotes.WARN_SECONDS);
        if (left !== null) {
            card.clock.textContent = left
                ? "Time remaining " + window.PlexoraRemotes.duration(left)
                : "Job time has run out — connect again.";
        }

        // Laid out rather than assigned: a failure is a headline, what the far
        // machine printed, and the fix, and `textContent` ran all three into
        // one paragraph. See services/failureMessage.js -- it also caps the
        // quoted output, which is what stops one broken machine from making
        // the two healthy cards beside it forty lines tall.
        window.PlexoraFailureMessage.paint(card.error, half.error);
        card.error.hidden = !half.error;

        this.paintPrompt(card, half.prompt);
        this.paintLog(card, entry);
        this.paintActions(card, live);
    };

    /**
     * Whatever SSH just asked, verbatim, with a box to answer it in.
     *
     * The prompt text is ssh's own and is not rewritten: it may be "Password:",
     * a Duo push, a passphrase for a specific key file, or the host-key
     * paragraph that wants "yes". Only the user can tell which, and a friendlier
     * label would be a guess about the one thing they have to read exactly.
     */
    /**
     * Whatever SSH just asked, verbatim, with a box to answer it in.
     *
     * The prompt text is ssh's own and is not rewritten: it may be "Password:",
     * a Duo push, a passphrase for a specific key file, or the host-key
     * paragraph that wants "yes". Only the user can tell which, and a friendlier
     * label would be a guess about the one thing they have to read exactly.
     *
     * Redrawn only when it is a DIFFERENT question. This runs every second and
     * the box is inside it: rebuilding it would take away whatever had been
     * typed, one character at a time.
     */
    RemotesSection.prototype.paintPrompt = function (card, prompt) {
        if (!prompt) {
            if (card.drawnPrompt !== null) card.promptSlot.replaceChildren();
            card.drawnPrompt = null;
            return;
        }
        if (card.drawnPrompt === prompt.id) return;
        card.drawnPrompt = prompt.id;

        const box = document.createElement("div");
        box.className = "settings-remote-prompt";

        const label = document.createElement("label");
        label.className = "settings-node-field";
        const text = document.createElement("span");
        text.textContent = prompt.text;
        label.appendChild(text);

        const input = document.createElement("input");
        // A host-key question is not a secret and hiding it would make it
        // unanswerable next to the fingerprint it is asking about; everything
        // else is. One shared predicate -- this page and the picker each had
        // their own, and disagreed about fingerprints.
        input.type = window.PlexoraRemotes.isSecret(prompt.text)
            ? "password" : "text";
        input.className = "form-control settings-remote-secret";
        input.autocomplete = "off";
        input.dataset.remote = card.name;
        label.appendChild(input);
        box.appendChild(label);

        const reply = (value) => {
            input.value = "";
            this.answer(card.name, prompt.id, value);
        };
        // The answers this question can be given by PRESSING something. The
        // same predicate the connection dialog draws from, because this card
        // used to offer a bare box and a Send button for a host-key question
        // whose only answer is the word `yes` -- which is not a thing anyone
        // should have to know, and which ssh will not accept as `y`.
        const choices = window.PlexoraRemotes.promptChoices(prompt.text);
        const submit = () => {
            // An empty box is not an answer -- see the connection dialog.
            if (!input.value && choices.length) return;
            reply(input.value);
        };
        choices.forEach((choice, index) => {
            const pick = document.createElement("button");
            pick.type = "button";
            pick.className = index === 0 ? "btn btn-primary"
                                         : "btn btn-secondary";
            pick.textContent = choice.label;
            pick.addEventListener("click", () => reply(choice.value));
            box.appendChild(pick);
        });
        const send = document.createElement("button");
        send.type = "button";
        // Demoted beside the buttons, for the reason the dialog gives: the
        // box is the fingerprint path, not the ordinary one.
        send.className = choices.length ? "btn btn-secondary" : "btn btn-primary";
        send.textContent = "Send";
        send.addEventListener("click", submit);
        input.addEventListener("keydown", (event) => {
            if (event.key === "Enter") submit();
        });
        box.appendChild(send);
        card.promptSlot.replaceChildren(box);
        // Deliberately NOT focused. The connection dialog does focus its box,
        // because it has just been opened for exactly this. Here the question
        // can arrive at a card behind somebody filling in the Add-a-server
        // form, and taking the cursor out of it mid-address would be the
        // dialog's helpfulness applied where it is an interruption.
    };

    /**
     * The connection log, as a terminal.
     *
     * Collapsed by default, because most of the time the card's own sentence
     * is the whole answer -- and opened when it is not, which is when ssh has
     * said something Plexora cannot summarise. Opening one is also what asks
     * for the deep tail: the list payload carries the last eight lines, and
     * two hundred is the number that includes the thing that went wrong.
     *
     * Everything about how it scrolls is services/logTerminal.js's, shared
     * with the connection modal, because the two of them disagreeing about
     * what a terminal does is how this went wrong the first time.
     */
    RemotesSection.prototype.buildLog = function (card) {
        const details = document.createElement("details");
        details.className = "settings-remote-log";
        const summary = document.createElement("summary");
        summary.textContent = "Connection log";
        const terminal = window.PlexoraLogTerminal.create({
            title: null,
            empty: "Nothing yet. Press Connect and this fills in.",
        });
        details.append(summary, terminal.element);
        details.addEventListener("toggle", () => {
            this.openLogs[card.name] = details.open;
            if (!details.open) return;
            // A pane that was hidden has no height to scroll, so the follow
            // has to happen once it is visible; and the deep tail is worth
            // asking for the moment somebody says they want to read it,
            // rather than at the next tick.
            terminal.follow();
            this.refresh();
        });
        card.log = details;
        card.terminal = terminal;
        return details;
    };

    RemotesSection.prototype.paintLog = function (card, entry) {
        const deep = window.PlexoraRemotes.focused(
            card.name, window.PlexoraRemotes.KIND_NODE) || {};
        const lines = (deep.log && deep.log.length) ? deep.log
            : (entry.node.log || []);
        card.log.hidden = !lines.length;
        card.terminal.paint(lines);
    };

    RemotesSection.prototype.buildActions = function (card) {
        const actions = document.createElement("div");
        actions.className = "settings-actions settings-remote-actions";

        const toggle = document.createElement("button");
        toggle.type = "button";
        toggle.addEventListener("click", () => {
            if (card.live) this.disconnect(card.name);
            else this.connect(card.name);
        });

        // Only ever shown for a connection that RENTS its machine -- see
        // paintActions. Disconnect leaves that machine running on purpose,
        // because reconnecting to it is then instant; these are the two other
        // answers to "I am finished", and they cost different things.
        const startVm = document.createElement("button");
        startVm.type = "button";
        startVm.className = "btn btn-outline-light";
        startVm.textContent = "Start VM";
        startVm.hidden = true;
        startVm.addEventListener("click", () => this.startVm(card));

        const stopVm = document.createElement("button");
        stopVm.type = "button";
        stopVm.className = "btn btn-outline-light";
        stopVm.textContent = "Stop VM";
        stopVm.hidden = true;
        stopVm.addEventListener("click", () => this.stopVm(card));

        const deleteVm = document.createElement("button");
        deleteVm.type = "button";
        deleteVm.className = "btn btn-outline-light";
        deleteVm.textContent = "Delete VM…";
        deleteVm.hidden = true;
        deleteVm.addEventListener("click", () => this.deleteVm(card));

        // Connect, and then -- for the one kind of profile that rents its
        // machine -- the two buttons that end the renting. Nothing else: Edit
        // and Delete are icons up in the head, so a card at rest has exactly
        // one thing to press.
        actions.append(toggle, startVm, stopVm, deleteVm);
        card.toggle = toggle;
        card.startVm = startVm;
        card.stopVm = stopVm;
        card.deleteVm = deleteVm;
        return actions;
    };

    RemotesSection.prototype.paintActions = function (card, live) {
        const was = card.live;
        card.live = live;
        if (card.gcloud) {
            if (live) {
                // A connected session is proof the machine is up, and it is
                // proof that arrives without asking Google anything.
                card.vmState = "RUNNING";
            } else if (was) {
                // It just disconnected, which for a profile that stops its VM
                // means the machine is on its way down. Nothing else on this
                // page would ever notice that finishing.
                this.recheckVm(card);
            }
        }
        const wanted = live ? "Disconnect" : "Connect";
        if (card.toggle.textContent !== wanted) {
            card.toggle.textContent = wanted;
            card.toggle.className = live ? "btn btn-outline-light"
                                         : "btn btn-primary";
        }
        const cloud = Boolean(card.gcloud);
        // Which of Start and Stop to offer depends on what the machine is
        // actually doing, which is why the card asks. Before it knows -- and
        // if asking failed, which a project without Compute permission will do
        // -- it offers Stop and not Start: that is what the card did before it
        // could ask at all, and a button that cannot work is better than a
        // page that has silently lost one.
        const state = card.vmState || "";
        const stopped = ["TERMINATED", "STOPPED", "SUSPENDED"]
            .indexOf(state) >= 0;
        const gone = state === "missing";
        card.startVm.hidden = !cloud || !stopped;
        card.stopVm.hidden = !cloud || stopped || gone;
        // Delete is offered only for a machine Plexora made. The server
        // refuses the other case twice over -- on the saved record and on the
        // label written to the instance itself -- and a button that is only
        // ever going to be refused should not be on the page at all. Nor is
        // there anything to delete when there is no VM.
        card.deleteVm.hidden = !cloud
            || card.gcloud.vm_source === "existing"
            || gone;
        if (cloud) {
            // A live session moves `vmState` above without anybody asking
            // Google, so the words on the buttons are re-derived here rather
            // than only where the answer arrives.
            this.paintVmState(card);
            this.askVmState(card);
        }
    };

    //: How each operating system is spelled where a person reads it. The
    //: stored values are lower-case identifiers -- they travel to a command
    //: line, not to a label -- and "macOS" in particular is not something a
    //: capitalise-the-first-letter rule would ever produce.
    var OS_WORDS = {
        windows: "Windows", macos: "macOS", linux: "Linux",
    };

    //: How a Compute Engine status reads where a person reads it.
    //: "missing" is not a failure: a profile whose VM has been deleted is a
    //: perfectly good profile, and connecting it again simply makes another.
    var VM_STATE_WORDS = {
        RUNNING: "running", TERMINATED: "stopped", STOPPED: "stopped",
        SUSPENDED: "suspended", STAGING: "starting", PROVISIONING: "starting",
        STOPPING: "stopping", REPAIRING: "repairing",
        missing: "no VM yet",
    };

    /**
     * Ask what the VM is doing -- once, and never from the poll.
     *
     * The connection list is re-read every second while anything is
     * happening. A Compute Engine round trip inside that loop would be a
     * gcloud subprocess per cloud profile per second for as long as somebody
     * had this page open, which is not a status display; it is a bill. So the
     * answer is fetched once per card and then only when something this page
     * did could have changed it.
     */
    RemotesSection.prototype.askVmState = function (card, force) {
        if (card.vmAsking) return;
        if (card.vmAsked && !force) return;
        card.vmAsking = true;
        card.vmAsked = true;
        window.PlexoraRemotes.vmStatus(card.name)
            .then((payload) => {
                card.vmState = (payload && payload.status) || "";
                // The buttons are chosen from this, and the answer arrived
                // after the paint that asked for it.
                this.paintActions(card, card.live);
                this.paintVmState(card);
            })
            .catch(() => { card.vmState = ""; })
            .finally(() => { card.vmAsking = false; });
    };

    /**
     * Put the machine's state on the buttons that change it.
     *
     * It had a line of its own on the card -- "VM stopped", "VM no VM yet" --
     * which is a fact about somebody's Compute Engine project sitting on a
     * card that is meant to say which machine this is and whether it is up.
     * It is not lost: WHICH of Start and Stop is offered already says which
     * way the machine is, this names it in words for the tooltip and the
     * screen reader, and it is the same word from the same map as before.
     */
    RemotesSection.prototype.paintVmState = function (card) {
        const word = VM_STATE_WORDS[card.vmState] || "";
        const says = word ? "This machine is " + word + "." : "";
        [card.startVm, card.stopVm, card.deleteVm].forEach((btn) => {
            if (btn) btn.title = says;
        });
    };

    /**
     * Stop the rented machine. Its disk, and everything in the bucket, stay.
     *
     * No confirmation: stopping is reversible, costs nothing but the time to
     * start it again, and the environment the first connection built is still
     * on the disk when it comes back.
     */
    /**
     * Start the machine without connecting to it.
     *
     * Connecting already starts a stopped VM, so this is not the only way up.
     * It is the way up for somebody who wants it warm before they need it --
     * and it matters more than it would have yesterday, because stopping on
     * disconnect is the default now and stopped is where one of these
     * profiles rests.
     *
     * No confirmation: it costs a minute and starts the meter on a machine
     * the user has already agreed to rent.
     */
    RemotesSection.prototype.startVm = function (card) {
        return window.PlexoraRemotes.vmStart(card.name)
            .then((payload) => this.sayVm(card, payload))
            .catch((e) => this.sayVmError(card, e));
    };

    RemotesSection.prototype.stopVm = function (card) {
        return window.PlexoraRemotes.vmStop(card.name)
            .then((payload) => this.sayVm(card, payload))
            .catch((e) => this.sayVmError(card, e));
    };

    /**
     * Delete the rented machine -- and say, in the question, what survives.
     *
     * The one thing somebody needs to be certain of before pressing this is
     * that their data is not what is being deleted, so the confirmation says
     * it outright rather than asking "are you sure?". It is true by
     * construction: `plexora.gcloud` has no way to delete storage at all.
     */
    RemotesSection.prototype.deleteVm = async function (card) {
        const cloud = card.gcloud || {};
        const asked = await window.PlexoraConfirm.fromText(
            "Delete the VM “" + (cloud.vm_name || card.name) + "”?\n\n"
            + "Your bucket gs://" + (cloud.bucket || "") + " and everything in "
            + "it are untouched — Plexora never deletes storage.\n\n"
            + "This also ends the disk charge a stopped VM keeps costing.\n\n"
            + "This connection stays saved. Connecting again creates a new VM "
            + "against the same bucket.", { confirm: "Delete VM" });
        if (!asked) return;
        return window.PlexoraRemotes.vmDelete(card.name)
            .then((payload) => this.sayVm(card, payload))
            .catch((e) => this.sayVmError(card, e));
    };

    RemotesSection.prototype.sayVm = function (card, payload) {
        // In the card's own notice slot rather than an alert: it is beside the
        // button that was pressed, and it does not have to be dismissed before
        // the next thing can happen.
        card.notice.classList.remove("settings-notice-error");
        card.notice.textContent = (payload && payload.message) || "";
        card.notice.hidden = !card.notice.textContent;
        // The verb reports where it is going -- STAGING, STOPPING -- and the
        // card shows that immediately rather than the state from before the
        // button was pressed. Google is asked again shortly, because these
        // are the transitions that take a minute and nothing else on this
        // page will notice them ending.
        if (payload && payload.status) {
            card.vmState = payload.status;
            this.paintActions(card, card.live);
            this.paintVmState(card);
        }
        this.recheckVm(card);
        return this.refresh();
    };

    //: How long to wait before asking Google what came of a start or a stop.
    //: Long enough for the transition to have finished in the ordinary case,
    //: and it is only ever one extra call per press.
    var VM_RECHECK_MS = 45000;

    RemotesSection.prototype.recheckVm = function (card) {
        if (card.vmRecheck) window.clearTimeout(card.vmRecheck);
        card.vmRecheck = window.setTimeout(() => {
            card.vmRecheck = null;
            this.askVmState(card, true);
        }, VM_RECHECK_MS);
    };

    RemotesSection.prototype.sayVmError = function (card, error) {
        card.notice.classList.add("settings-notice-error");
        card.notice.textContent = error.message || "That did not work.";
        card.notice.hidden = false;
    };

    /**
     * Connecting happens in the connection modal, here as everywhere else --
     * and it opens a DATA NODE, which is the only kind of connection Plexora
     * offers from inside itself.
     *
     * This button used to run Plexora on the far machine and tunnel the viewer
     * back, which made the Settings page a place where the host Plexora runs
     * on could be redefined from inside the running app. That is one concept
     * too many. The machine Plexora is running on is Local, always; everything
     * reached from it over SSH is Remote. If the base environment should BE the
     * cluster, Plexora is launched there -- `plexora connect`, a terminal, Open
     * OnDemand, JupyterHub -- and from that instance the cluster is Local.
     *
     * The saved profile is the same record either way, which is why the
     * advanced fields on the form below still exist: `plexora connect` reads
     * them from the command line.
     *
     * The card behind the dialog keeps its own prompt box on purpose: a
     * question can arrive at a card whose connection somebody opened from
     * another surface entirely, and a Settings page that showed "Needs your
     * password" with nowhere to type it would be a dead end. Two prompt
     * surfaces, one heuristic for whether the answer is a secret.
     */
    RemotesSection.prototype.connect = function (name) {
        const entry = (window.PlexoraRemotes.snapshot().entries || [])
            .find((item) => item.name === name);
        return window.PlexoraConnectionModal.open({
            name: name,
            kind: window.PlexoraRemotes.KIND_NODE,
            intent: entry && entry.filesOnly
                ? "Opens an SFTP connection to that machine. Nothing is "
                  + "started there; its images are streamed to this Plexora."
                : "Opens a data node on that machine. Plexora stays here; "
                  + "files over there become usable on every data field.",
        });
    };

    /**
     * The presets, on the page, where a second form used to be.
     *
     * This section used to carry a hand-written "add a server" form beside a
     * button that opened the catalogue. The two asked the same questions --
     * name, launch command, install, cores, memory, walltime, job options --
     * with two sets of boxes, two sources for the same three defaults and one
     * test whose only job was keeping them in step. The catalogue asks them
     * with the site's answers already filled in, so the form was the half to
     * retire; the three things only it had (a data directory, extra ports, and
     * the bind-to-node switch) moved into the preset form's Advanced.
     *
     * The cards come from connectionModal.js rather than being drawn again
     * here: one grid, one card, one request for a catalogue that never
     * changes. Choosing one opens the dialog on that preset's form.
     */
    RemotesSection.prototype.drawCatalogue = function () {
        const slot = el("settings_remote_catalogue");
        if (!slot || !window.PlexoraConnectionModal.recipeGrid) return;
        window.PlexoraConnectionModal
            .recipeGrid((recipe) => this.openRecipe(recipe.id, null))
            .then((grid) => slot.replaceChildren(grid))
            .catch(() => {});
    };

    /**
     * One preset's form: empty for a new machine, filled in for a saved one.
     *
     * `remote` is the profile from the poll, whole -- the dialog reads the
     * address, the job line and the switches out of it. Which preset that is
     * was decided by the server (`recipes.for_remote`), including for every
     * profile written before a profile recorded which preset made it.
     */
    RemotesSection.prototype.openRecipe = function (id, remote) {
        return window.PlexoraConnectionModal.open({
            kind: window.PlexoraRemotes.KIND_NODE,
            view: "recipe",
            recipe: id,
            remote: remote,
            intent: "Start from the machine you use. You can change any of it "
                    + "afterwards.",
        });
    };

    RemotesSection.prototype.disconnect = function (name) {
        return window.PlexoraRemotes
            .disconnect(name, window.PlexoraRemotes.KIND_NODE)
            .catch(() => {});
    };

    RemotesSection.prototype.answer = function (name, id, value) {
        return window.PlexoraRemotes
            .answer(name, window.PlexoraRemotes.KIND_NODE, id, value)
            .catch(() => {});
    };

    /**
     * Drop the saved connection. For a rented machine, say what that leaves.
     *
     * Forgetting a profile has never touched anything on the far side, and for
     * every other kind of connection that is obvious -- the machine was
     * somebody else's before Plexora heard of it. For a VM Plexora created it
     * is not obvious at all, and the mistake it invites is expensive in the
     * quiet direction: an instance still running, still billing, with nothing
     * left on this page that knows its name. So the question says so, and
     * points at the button that does end it.
     *
     * Every other kind asks too, which it did not use to. That was defensible
     * while this was a button in a row of buttons with the word "Forget" on
     * it; it is not defensible for a trash icon beside a pencil, where the
     * whole distance between "edit this" and "delete this" is about eight
     * pixels of mouse travel and no words at all.
     */
    RemotesSection.prototype.forget = async function (name, card) {
        const cloud = card && card.gcloud;
        if (!cloud) {
            const asked = await window.PlexoraConfirm.fromText(
                "Delete “" + name + "”?\n\nPlexora forgets how to reach this "
                + "machine. Nothing on the machine itself is touched, and you "
                + "can add it again at any time.", { confirm: "Delete" });
            if (!asked) return;
        }
        if (cloud) {
            const own = cloud.vm_source === "existing";
            const asked = await window.PlexoraConfirm.fromText(
                "Forget “" + name + "”?\n\n"
                + (own
                    ? "Your VM “" + (cloud.vm_name || name) + "” is left "
                      + "exactly as it is — Plexora never stops or deletes a "
                      + "machine it did not create.\n\n"
                    : "The VM “" + (cloud.vm_name || name) + "” is left as it "
                      + "is, and a stopped one keeps billing for its disk — "
                      + "use “Delete VM…” first if you are finished with "
                      + "it.\n\n")
                + "Your bucket gs://" + (cloud.bucket || "") + " is untouched "
                + "either way.", { confirm: "Forget" });
            if (!asked) return;
        }
        return window.PlexoraRemotes.forget(name).catch(() => {});
    };

    RemotesSection.prototype.edit = function (remote) {
        if (!remote || !remote.name) return;
        // Straight back to the form this profile was described in. What used
        // to be here filled a second, hand-written form in from the same
        // fields -- see drawCatalogue for why that form is gone.
        this.openRecipe(remote.recipe || "ssh", remote);
    };

    // -- Updates ----------------------------------------------------------
    //
    // A reading of /update/check?auto=1 -- the throttled one, so opening
    // Settings never costs PyPI a request the background check did not already
    // make -- and the two preferences. The button opens the Help menu's dialog
    // rather than a second copy of it.
    function UpdatesSection() {}

    UpdatesSection.prototype.start = function () {
        const check = el("settings_updates_check");
        const auto = el("settings_updates_auto");
        const unskip = el("settings_updates_unskip");
        check?.addEventListener("click", () => window.PlexoraUpdates?.open());
        auto?.addEventListener("change", async () => {
            await window.PlexoraUpdates?.savePrefs({ auto_check: auto.checked });
            if (!auto.checked) window.PlexoraUpdates?.setBadge(false);
            this.load();
        });
        unskip?.addEventListener("click", async () => {
            await window.PlexoraUpdates?.savePrefs({ skipped_version: null });
            this.load();
            window.PlexoraUpdates?.autoCheck();
        });
        this.load();
    };

    UpdatesSection.prototype.load = async function () {
        let info = {};
        try {
            const response = await fetch(plexoraUrl("update/check?auto=1"), { cache: "no-store" });
            info = await response.json();
        } catch (error) {
            info = {};
        }
        const version = el("settings_updates_version");
        const meta = el("settings_updates_meta");
        const auto = el("settings_updates_auto");
        const skipped = el("settings_updates_skipped");
        const unskip = el("settings_updates_unskip");
        if (version) version.textContent = info.current ? `Plexora ${info.current}` : "Unknown";
        if (meta) {
            const where = { desktop: "the desktop app", notebook: "a notebook",
                            browser: "a browser" }[info.mode] || "";
            const bits = [];
            if (where) bits.push(`Running in ${where}.`);
            if (info.available && info.latest) bits.push(`Version ${info.latest} is available.`);
            else if (info.last_checked) bits.push(`Last checked ${new Date(info.last_checked).toLocaleString()}.`);
            if (!info.can_install && info.reason && info.mode !== "desktop") bits.push(info.reason);
            meta.textContent = bits.join(" ");
        }
        if (auto) auto.checked = info.auto_check !== false;
        const skip = info.skipped && info.latest;
        if (skipped) {
            skipped.hidden = !skip;
            skipped.textContent = skip ? `Version ${info.latest} is being skipped: it gets no dot on the Help menu.` : "";
        }
        if (unskip) unskip.hidden = !skip;
    };

    // -- Usage data -------------------------------------------------------
    //
    // The telemetry mode and its reason, from /telemetry/status. The radios
    // write the setting; an environment variable or the service can still
    // decide instead, and then the radios are disabled and the reason shown,
    // because a choice that silently does nothing is worse than none.
    function TelemetrySection() {}

    const TELEMETRY_OVERRIDES = {
        do_not_track: "DO_NOT_TRACK is set in Plexora's environment, so nothing is sent.",
        env: "PLEXORA_TELEMETRY is set in Plexora's environment, and it decides.",
        server: "The telemetry service has paused this version; nothing is sent.",
        testing: "This server is running under a test harness; nothing is sent.",
    };

    TelemetrySection.prototype.start = function () {
        for (const radio of document.querySelectorAll('input[name="settings_telemetry"]')) {
            radio.addEventListener("change", async () => {
                if (!radio.checked) return;
                this.draw(await postJson("telemetry/mode", { mode: radio.value }));
            });
        }
        el("settings_telemetry_reset")?.addEventListener("click", async () => {
            this.draw(await postJson("telemetry/reset", {}));
        });
        el("settings_telemetry_preview")?.addEventListener("click", async () => {
            const body = el("settings_telemetry_preview_body");
            if (!body) return;
            if (!body.hidden) {
                body.hidden = true;
                return;
            }
            const answer = await getJson("telemetry/preview");
            const note = answer.would_send ? "" : (answer.mode === "off"
                ? "// Telemetry is off: nothing would be sent.\n"
                : "// No telemetry service is configured: nothing leaves this machine.\n");
            body.textContent = note + JSON.stringify(answer.body || {}, null, 2);
            body.hidden = false;
        });
        el("settings_telemetry_send")?.addEventListener("click", async () => {
            const button = el("settings_telemetry_send");
            if (button) button.disabled = true;
            const answer = await postJson("telemetry/send", {});
            if (button) button.disabled = false;
            this.draw(answer.status || {}, answer.outcome);
        });
        this.load();
    };

    TelemetrySection.prototype.load = async function () {
        this.draw(await getJson("telemetry/status"));
    };

    TelemetrySection.prototype.draw = function (status, outcome) {
        if (!status || status.mode === undefined) return;
        const overridden = status.source in TELEMETRY_OVERRIDES
            || (status.source === "ceiling" && status.ceiling);
        for (const radio of document.querySelectorAll('input[name="settings_telemetry"]')) {
            radio.checked = radio.value === status.mode;
            radio.disabled = Boolean(overridden);
        }
        const override = el("settings_telemetry_override");
        if (override) {
            override.hidden = !overridden;
            text(override, status.source === "ceiling"
                ? `The telemetry service caps this version at ${status.ceiling}.`
                : TELEMETRY_OVERRIDES[status.source] || "");
        }
        text(el("settings_telemetry_id"), status.install_id || "None yet");
        const meta = el("settings_telemetry_meta");
        const bits = [];
        const up = status.uploader || {};
        if (!status.endpoint_configured) bits.push("No telemetry service is configured, so nothing leaves this machine.");
        else if (up.last_upload) bits.push(`Last sent ${new Date(up.last_upload * 1000).toLocaleString()}.`);
        else bits.push("Nothing sent yet.");
        const pending = status.pending || {};
        if (pending.counter_rows || pending.records) {
            bits.push(`${(pending.counter_rows || 0) + (pending.records || 0)} rows queued here.`);
        }
        if (outcome) {
            const words = { sent: "Sent.", nothing: "Nothing to send.", backoff: "The service did not answer recently; try again later.",
                            off: "Telemetry is off.", no_endpoint: "No telemetry service is configured.",
                            failed: "The service could not be reached.",
                            unregistered: "Not sent: this install is not registered with the service.",
                            rejected: "Not sent: the service refused the upload.",
                            paused: "The service has paused uploads from this version." };
            bits.push(words[outcome] || `Upload: ${outcome}.`);
        }
        // Why there is no token, in the uploader's own words: without it a
        // refused registration looks exactly like "Nothing sent yet."
        if (status.endpoint_configured && up.problem) bits.push(up.problem);
        text(meta, bits.join(" "));
        const send = el("settings_telemetry_send");
        if (send) send.hidden = !status.endpoint_configured || status.mode === "off";
    };

    // -- License -----------------------------------------------------------

    // The plan from /license/status, and the three ways to add Pro: connect
    // this device (a short code approved at account.biocognia.com), an
    // activation code or token minted in the portal, or an offline file.
    // Nothing is asked of the BioCognia platform until one of these buttons is
    // pressed; the status itself is answered locally. Plexora never sees a
    // password: signing in happens in the browser, at the portal.
    function LicenseSection() {
        this.connecting = null;
        //: The licence last drawn, and the ask for the account that is out
        //: (a later draw makes an earlier answer stale).
        this.info = null;
        this.asking = 0;
        this.crediting = false;
        this.onReturn = null;
    }

    //: Each state as [plan, status chip, tone]. The tone is the plan card's
    //: `data-tone` (settings.css .license-plan): gold for working Pro, amber
    //: for Pro that needs attention, red for a licence that has lapsed.
    const LICENSE_STATES = {
        free: ["Free", "", "free"],
        trial: ["Pro", "Trial", "pro"],
        pro_active: ["Pro", "Active", "pro"],
        offline_valid: ["Pro", "Offline licence", "pro"],
        grace: ["Pro", "Expired — grace period", "warn"],
        expired: ["Free", "Pro licence expired", "lapsed"],
        revoked: ["Free", "Pro licence no longer active", "lapsed"],
        invalid: ["Free", "Licence could not be verified", "lapsed"],
    };

    const CERTIFICATE_LINE = /BIOC1\.[A-Za-z0-9]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+/;

    function day(seconds) {
        return seconds ? new Date(seconds * 1000).toLocaleDateString() : "";
    }

    LicenseSection.prototype.start = function () {
        document.querySelectorAll(".license-switch-option").forEach((option) => {
            option.addEventListener("click", () => this.mode(option.dataset.licenseMode));
        });
        el("settings_license_connect")?.addEventListener("click", () => this.connect());
        el("settings_license_connect_cancel")?.addEventListener("click", () => this.stopConnecting(""));
        el("settings_license_activate")?.addEventListener("click", () => this.activate());
        el("settings_license_key")?.addEventListener("keydown", (event) => {
            if (event.key === "Enter") this.activate();
        });
        el("settings_license_install")?.addEventListener("click", () => this.install());
        // A target=_blank link opens no window in the desktop app: the shell
        // sends these to the browser instead.
        ["settings_license_pricing", "settings_license_trial", "settings_account_manage"].forEach((id) => {
            el(id)?.addEventListener("click", (event) => {
                if (!window.PlexoraDesktop) return;
                event.preventDefault();
                window.PlexoraDesktop.openUrl(event.currentTarget.href).catch(() => {});
            });
        });
        el("settings_account_topup")?.addEventListener("click", (event) => {
            openExternal(event.currentTarget.dataset.href || "");
        });
        // Credits bought in the browser are in the balance at once: coming
        // back to this window asks again.
        this.onReturn = () => {
            if (document.visibilityState !== "hidden" && this.info) this.credits(this.info);
        };
        if (typeof window.addEventListener === "function") window.addEventListener("focus", this.onReturn);
        if (typeof document.addEventListener === "function") {
            document.addEventListener("visibilitychange", this.onReturn);
        }
        const readLicenceFile = async (file) => {
            if (!file) return;
            // The certificate is one line of the file; the rest is comments.
            const found = CERTIFICATE_LINE.exec(await file.text());
            el("settings_license_text").value = found ? found[0] : "";
            text(el("settings_license_file_name"), file.name);
            this.say(found ? "" : "That file does not contain a licence certificate.");
        };
        el("settings_license_file")?.addEventListener("change", (event) => {
            readLicenceFile(event.target.files && event.target.files[0]);
        });
        // In the desktop app a file dropped from Explorer or Finder arrives as
        // a path, which the file input under it never sees: the box takes it
        // through core's drop registry and reads it here, the same as a pick.
        const licenceInput = el("settings_license_file");
        const licenceBox = typeof licenceInput?.closest === "function"
            ? licenceInput.closest(".license-drop") : null;
        if (licenceBox && typeof attachDropTarget === "function") {
            attachDropTarget(licenceBox, {
                filter: "any", mode: "file", count: "one",
                accepts: (path, name) => (/\.(bioc|txt)$/i.test(name)
                    ? true : "Drop the .bioc licence file here."),
                hint: () => "Read licence file",
                onDrop: async (path) => {
                    try {
                        readLicenceFile(await window.PlexoraDesktop.fileFromPath(path));
                    } catch (error) {
                        this.say(error.message || "That file could not be read.");
                    }
                },
            });
        }
        el("settings_license_refresh")?.addEventListener("click", () => this.act("settings/license/refresh"));
        el("settings_license_deactivate")?.addEventListener("click", async () => {
            const go = await window.PlexoraConfirm.ask({
                title: "Release this device?",
                body: "This frees its slot on your seat, and Plexora here goes back to Free. "
                      + "Everything you have made stays as it is.",
                confirm: "Release",
            });
            if (go) this.act("settings/license/deactivate");
        });
        el("settings_license_remove")?.addEventListener("click", async () => {
            const go = await window.PlexoraConfirm.ask({
                title: "Remove the licence from this machine?",
                body: "Plexora here goes back to Free. The device stays connected to your seat "
                      + "until it is released here or in the portal at account.biocognia.com.",
                confirm: "Remove",
            });
            if (go) this.act("settings/license/remove");
        });
        // The website: the browser holds the licence (services/licenseClient.js).
        el("settings_license_forget")?.addEventListener("click", () => this.forget());
        // A change made elsewhere -- another tab, the background refresh --
        // told by the site's host page (services/shell.js).
        this.onExternal = (event) => { if (event && event.detail) this.draw(event.detail); };
        if (typeof window.addEventListener === "function") {
            window.addEventListener("plexora:license-external", this.onExternal);
        }
        this.load();
    };

    /** Forget this browser: release its device on the seat, then clear what
     *  the browser keeps. A release that fails asks before forgetting anyway. */
    LicenseSection.prototype.forget = async function () {
        const go = await window.PlexoraConfirm.ask({
            title: "Forget this browser?",
            body: "Its device is released on your seat and the licence is cleared here. "
                  + "Everything you have made stays as it is.",
            confirm: "Forget",
        });
        if (!go) return;
        const answer = await this.act("settings/license/forget");
        if (answer.ok || !answer.release_failed) return;
        const anyway = await window.PlexoraConfirm.ask({
            title: "Forget it anyway?",
            body: `${answer.error || "Its device could not be released."} `
                  + "It stays on your seat until you sign it out at account.biocognia.com.",
            confirm: "Forget Anyway",
        });
        if (anyway) await this.act("settings/license/forget", { force: true });
    };

    LicenseSection.prototype.stop = function () {
        // A device-code poll ends with the page: the code can be asked for
        // again, and `poll` checks `connecting` before and after each ask.
        const run = this.connecting;
        if (run && run.timer) clearTimeout(run.timer);
        this.connecting = null;
        if (this.onExternal && typeof window.removeEventListener === "function") {
            window.removeEventListener("plexora:license-external", this.onExternal);
        }
        if (!this.onReturn) return;
        if (typeof window.removeEventListener === "function") window.removeEventListener("focus", this.onReturn);
        if (typeof document.removeEventListener === "function") {
            document.removeEventListener("visibilitychange", this.onReturn);
        }
    };

    LicenseSection.prototype.load = async function () {
        const answer = await getJson("license/status");
        if (answer.license) window.PlexoraPro?.adopt?.(answer.license);
        this.draw(answer.license || {});
    };

    /** Show one way of adding a licence: "connect", "key" or "file". */
    LicenseSection.prototype.mode = function (wanted) {
        document.querySelectorAll(".license-switch-option").forEach((option) => {
            const active = option.dataset.licenseMode === wanted;
            option.classList.toggle("is-active", active);
            option.setAttribute("aria-pressed", active ? "true" : "false");
        });
        document.querySelectorAll(".license-mode").forEach((panel) => {
            panel.hidden = panel.dataset.licenseMode !== wanted;
        });
        this.say("");
    };

    LicenseSection.prototype.say = function (message) {
        const node = el("settings_license_error");
        show(node, Boolean(message));
        text(node, message || "");
    };

    LicenseSection.prototype.act = async function (path, body) {
        this.say("");
        const answer = await postJson(path, body || {});
        window.PlexoraPro?.forget();
        if (!answer.ok) this.say(answer.error || "That did not work.");
        if (answer.license) {
            window.PlexoraPro?.adopt?.(answer.license);
            this.draw(answer.license, answer.outcome);
        }
        return answer;
    };

    /** Connect this device: ask for a code, show it with the portal link, and
     *  poll until the person approves (or declines) in the browser. */
    LicenseSection.prototype.connect = async function () {
        if (this.connecting) return;
        this.say("");
        const button = el("settings_license_connect");
        if (button) button.disabled = true;
        const answer = await postJson("settings/license/connect", {
            name: (el("settings_license_connect_name")?.value || "").trim(),
            cluster: Boolean(el("settings_license_connect_cluster")?.checked),
        });
        if (!answer.ok || !answer.code) {
            if (button) button.disabled = false;
            this.say(answer.error || "Could not reach the BioCognia platform.");
            return;
        }
        const run = { code: answer.code, timer: null,
                      until: Date.now() + (answer.expires_in || 900) * 1000 };
        this.connecting = run;
        text(el("settings_license_code"), answer.code);
        const link = el("settings_license_verify");
        if (link) {
            link.href = answer.verify_url;
            text(link, answer.verify_url.replace(/^https?:\/\//, ""));
        }
        text(el("settings_license_waiting"), "Waiting for you to approve it in the browser…");
        show(el("settings_license_connect_box"), true);
        show(el("settings_license_connect_cancel"), true);
        show(button, false);
        if (answer.verify_url) window.open(answer.verify_url, "_blank", "noopener");
        const every = Math.max(1, answer.interval || 5) * 1000;
        const poll = async () => {
            if (this.connecting !== run) return;
            if (Date.now() > run.until) {
                this.stopConnecting("The code expired before it was approved. Connect again for a new one.");
                return;
            }
            const reply = await postJson("settings/license/connect/poll", { code: run.code });
            if (this.connecting !== run) return;
            if (reply.ok && reply.pending) {
                run.timer = setTimeout(poll, Math.max(every, (reply.retry_after || 0) * 1000));
                return;
            }
            this.stopConnecting(reply.ok ? "" : (reply.error || "The device was not connected."));
            window.PlexoraPro?.forget();
            if (reply.license) {
                window.PlexoraPro?.adopt?.(reply.license);
                this.draw(reply.license);
            }
        };
        run.timer = setTimeout(poll, every);
    };

    LicenseSection.prototype.stopConnecting = function (message) {
        const run = this.connecting;
        if (run && run.timer) clearTimeout(run.timer);
        this.connecting = null;
        show(el("settings_license_connect_box"), false);
        show(el("settings_license_connect_cancel"), false);
        const button = el("settings_license_connect");
        show(button, true);
        if (button) button.disabled = false;
        this.say(message);
    };

    LicenseSection.prototype.activate = async function () {
        const credential = (el("settings_license_key")?.value || "").trim();
        if (!credential) {
            this.say("Enter your licence key from account.biocognia.com (BIOC-XXXX-XXXX-XXXX-XXXX), "
                     + "an activation code or a BIOCT1_ token.");
            return;
        }
        const button = el("settings_license_activate");
        if (button) button.disabled = true;
        const answer = await this.act("settings/license/activate", {
            credential,
            name: (el("settings_license_name")?.value || "").trim(),
            cluster: Boolean(el("settings_license_cluster")?.checked),
        });
        if (button) button.disabled = false;
        if (answer.ok) el("settings_license_key").value = "";
    };

    LicenseSection.prototype.install = async function () {
        const certificate = el("settings_license_text")?.value || "";
        if (!certificate.trim()) {
            this.say("Choose or paste a .bioc licence file.");
            return;
        }
        const answer = await this.act("settings/license/install", { certificate });
        if (answer.ok) {
            el("settings_license_text").value = "";
            text(el("settings_license_file_name"), "Choose a .bioc file");
        }
    };

    LicenseSection.prototype.draw = function (info, outcome) {
        if (!info || !info.state) return;
        const [plan, status, tone] = LICENSE_STATES[info.state] || [info.paid ? "Pro" : "Free", info.state, "free"];
        const card = el("settings_license_card");
        if (card) card.dataset.tone = tone;
        text(el("settings_license_plan"), plan);
        const chip = el("settings_license_status");
        text(chip, status);
        show(chip, Boolean(status));

        // The facts: label and value, each a row of the definition list.
        const facts = [];
        // The licence's end, never the certificate's: that one is renewed
        // online unseen. A renewal date appears only when it needs acting on.
        const validity = info.validity || {};
        if (validity.until) {
            const label = info.trial ? (validity.ended ? "Trial ended" : "Trial ends")
                : ["job", "ci"].includes(info.environment?.type) ? (validity.ended ? "This job's licence ended" : "This job's licence ends")
                : (validity.ended ? "Ended" : "Valid until");
            facts.push([label, day(validity.until)]);
        }
        if (validity.ended && info.state === "grace" && info.grace_until) {
            facts.push(["Pro features stop", day(info.grace_until)]);
        }
        if (info.environment?.type) {
            const browser = info.environment.type === "browser";
            const kind = info.environment.type === "cluster" ? "Cluster"
                : ["job", "ci"].includes(info.environment.type) ? "Job" : browser ? "Browser" : "Device";
            facts.push([kind, info.environment.name || (browser ? "This browser" : "This machine")]);
        }
        if (info.use_class) {
            facts.push(["Licensed for", info.use_class.charAt(0).toUpperCase() + info.use_class.slice(1) + " use"]);
        }
        // What this licence unlocks, and what it lacks: "External MCP access:
        // Not included" (it is off by default) is what explains an outside
        // agent's refusal.
        if (info.paid) {
            (info.unlocks || []).forEach((row) => {
                facts.push([row.label, row.granted ? "Included" : "Not included"]);
            });
        }
        const list = el("settings_license_facts");
        if (list) {
            list.replaceChildren(...facts.map(([label, value]) => {
                const row = document.createElement("div");
                const dt = document.createElement("dt");
                const dd = document.createElement("dd");
                dt.textContent = label;
                dd.textContent = value;
                row.append(dt, dd);
                return row;
            }));
            show(list, facts.length > 0);
        }

        // Everything that is a sentence rather than a fact.
        const notes = [];
        if (validity.renew === "file") {
            notes.push(validity.renew_by
                ? `This offline licence file works until ${day(validity.renew_by)}; download a new one at account.biocognia.com before then.`
                : "This offline licence file has run out; download a new one at account.biocognia.com.");
        } else if (validity.renew === "online") {
            notes.push(validity.renew_by
                ? `Connect to the internet by ${day(validity.renew_by)} so Plexora can renew it, or click Check Now.`
                : "Pro features are paused until this licence is renewed: connect to the internet and click Check Now.");
        }
        if (info.state === "free" && !info.service_configured) {
            notes.push(info.offline_only
                ? "BIOCOGNIA_OFFLINE is set: no licensing network calls are made."
                : "No BioCognia platform is configured for this build; offline licence files still work.");
        }
        if (["expired", "revoked"].includes(info.state)) {
            notes.push("Everything you made with Pro features is untouched.");
        }
        if (info.clock_rollback) notes.push("This computer's clock is behind a time Plexora has already seen.");
        if (outcome) {
            notes.push({ ok: "Checked: all good.", renewed: "Checked: a renewed licence was installed.",
                         revoked: "Checked: this licence is no longer active." }[outcome] || "");
        }
        const meta = el("settings_license_meta");
        const said = notes.filter(Boolean).join(" ");
        text(meta, said);
        show(meta, Boolean(said));
        // Plexora's Connect may have saved a SCIMAP Pro certificate too: its card reads again.
        if (typeof CustomEvent === "function" && typeof document.dispatchEvent === "function") {
            document.dispatchEvent(new CustomEvent("plexora:license-drawn"));
        }

        // Where Pro is bought, whenever it is not running here or is only a
        // trial: the pricing page, and the trial beside it while the platform
        // can start one.
        const buy = el("settings_license_buy");
        const pricing = el("settings_license_pricing");
        if (pricing && info.pricing_url) pricing.href = info.pricing_url;
        const trial = el("settings_license_trial");
        if (trial && info.trial_url) trial.href = info.trial_url;
        show(el("settings_license_trial_offer"), Boolean(info.trial_url) && !info.trial);
        show(buy, !info.paid || Boolean(info.trial));

        text(el("settings_license_add_title"), info.paid ? "Replace this licence" : "Add a licence");
        const activated = ["cache", "token"].includes(info.source) && info.state !== "invalid";
        show(el("settings_license_refresh"), activated && info.service_configured);
        show(el("settings_license_deactivate"), info.source === "cache" && info.service_configured
             && info.state !== "invalid");
        show(el("settings_license_remove"), info.source === "cache");
        show(el("settings_license_forget"), info.source === "cache");

        this.info = info;
        this.account(info);
        this.credits(info);
    };

    // -- the account ---------------------------------------------------------

    /** Why this device cannot say who it is signed in as, or "" when it can:
     *  only a device connected to the platform has someone to ask about. */
    function accountUnavailable(info) {
        if (!["cache", "token"].includes(info.source) || info.state === "invalid") {
            return info.source === "file"
                ? "This licence came from an offline file. Your account shows here on a device "
                  + "connected to account.biocognia.com."
                : `Connect this ${window.PlexoraBackend?.kind === "browser" ? "browser" : "device"} below to see your account here.`;
        }
        if (["job", "ci"].includes(info.environment?.type)) return "A job's licence has no account of its own.";
        if (!info.service_configured || info.offline_only) {
            return "Your account shows here when Plexora can reach account.biocognia.com.";
        }
        return "";
    }

    /** "AL" for Ada Lovelace; the email's first letter without a name. */
    function initials(name, email) {
        const words = String(name || "").trim().split(/\s+/).filter(Boolean);
        if (words.length) return (words[0][0] + (words.length > 1 ? words[words.length - 1][0] : "")).toUpperCase();
        return String(email || "?").charAt(0).toUpperCase();
    }

    /** Who this device is signed in as, from GET /settings/license/account:
     *  asked each time the licence is drawn, and held in the page only. */
    LicenseSection.prototype.account = async function (info) {
        const card = el("settings_account");
        const name = el("settings_account_name");
        const email = el("settings_account_email");
        const note = el("settings_account_note");
        const letters = el("settings_account_initials");
        const manage = el("settings_account_manage");
        if (manage && info.portal_url) manage.href = info.portal_url;
        const ask = ++this.asking;
        const paint = (state, title, line, mail, initial) => {
            if (card) card.dataset.state = state;
            text(name, title);
            text(email, mail || "");
            show(email, Boolean(mail));
            text(note, line);
            show(note, Boolean(line));
            show(manage, state === "shown");
            text(letters, initial || "");
            show(letters, Boolean(initial));
            show(el("settings_account_icon"), !initial);
        };
        const why = accountUnavailable(info);
        if (why) {
            paint("none", "Not signed in", why);
            return;
        }
        paint("loading", "Loading your account…", "");
        const answer = await getJson("settings/license/account");
        if (ask !== this.asking) return;
        if (!answer.ok || !answer.account || !answer.account.email) {
            paint("unavailable", "Signed in", answer.error
                || "Your account shows here when this computer can reach account.biocognia.com.");
            return;
        }
        const who = answer.account;
        const org = who.org || {};
        const where = org.kind === "personal" ? "Personal account" : (org.name || "");
        paint("shown", who.name || who.email, where, who.name ? who.email : "", initials(who.name, who.email));
    };

    /** "2,000": whole credits from 100 up, one decimal under it. */
    function creditCount(value) {
        const n = Number(value) || 0;
        const rounded = n >= 100 ? Math.round(n) : Math.round(n * 10) / 10;
        return rounded.toLocaleString("en-US");
    }

    function openExternal(target) {
        if (!/^https:\/\//.test(target)) return;
        if (window.PlexoraDesktop && typeof window.PlexoraDesktop.openUrl === "function") {
            Promise.resolve(window.PlexoraDesktop.openUrl(target)).catch(() => {});
            return;
        }
        window.open(target, "_blank", "noopener");
    }

    /** The organisation's Plexora AI credits, from GET /ai/v1/balance, on a
     *  connected licence with AI; hidden otherwise. A failed ask after a good
     *  one keeps the number that was shown. */
    LicenseSection.prototype.credits = async function (info) {
        const card = el("settings_account_credits");
        const count = el("settings_account_credits_count");
        const note = el("settings_account_credits_note");
        const topUp = el("settings_account_topup");
        const allowed = Boolean(window.PlexoraPro?.allows?.("ai")) && !accountUnavailable(info);
        show(card, allowed);
        if (!allowed || this.crediting) return;
        this.crediting = true;
        let answer;
        try {
            answer = await getJson("ai/v1/balance");
        } finally {
            this.crediting = false;
        }
        if (!answer.ok || answer.available_credits === undefined) {
            if (card && card.dataset.known) return;
            text(count, "—");
            text(note, answer.error || "The balance could not be read.");
            show(note, true);
            show(topUp, false);
            return;
        }
        if (card) card.dataset.known = "1";
        text(count, creditCount(answer.available_credits));
        // The member's own monthly limit, when the organisation set one.
        const member = answer.member || {};
        const limit = member.limit_credits;
        const line = limit === null || limit === undefined ? ""
            : `Your monthly limit: ${creditCount(member.used_credits)} of ${creditCount(limit)} used.`;
        text(note, line);
        show(note, Boolean(line));
        const page = answer.action_url || answer.top_up_url;
        const safe = typeof page === "string" && /^https:\/\//.test(page) ? page : "";
        if (topUp) {
            topUp.dataset.href = safe;
            topUp.title = safe && answer.action_label ? String(answer.action_label) : "";
        }
        show(topUp, Boolean(safe));
    };

    // -- Advanced (the desktop app's) -------------------------------------
    //
    // "Browser rendering" (plexora/browser_rendering.py), from
    // /settings/advanced: auto or off, off until the website's GA. A radio
    // writes it; a project already open keeps the path its tiles came by.
    function AdvancedSection() {}

    AdvancedSection.prototype.start = function () {
        for (const radio of document.querySelectorAll('input[name="settings_rendering"]')) {
            radio.addEventListener("change", async () => {
                if (!radio.checked) return;
                this.draw(await postJson("settings/advanced", { browser_rendering: radio.value }));
            });
        }
        getJson("settings/advanced").then((state) => this.draw(state));
    };

    AdvancedSection.prototype.draw = function (state) {
        if (!state || !state.browser_rendering) {
            text(el("settings_rendering_note"), (state && state.error) || "");
            return;
        }
        for (const radio of document.querySelectorAll('input[name="settings_rendering"]')) {
            radio.checked = radio.value === state.browser_rendering;
        }
        const paths = state.paths || {};
        const taken = Object.keys(paths).filter((kind) => paths[kind] === "browser")
            .map((kind) => kind.replace(/_/g, " "));
        text(el("settings_rendering_note"), taken.length
            ? `Read by this window: ${taken.join(", ")}. Applies to projects opened after the change.`
            : "Applies to projects opened after the change.");
    };

    // -- SCIMAP Pro's licence ------------------------------------------------
    //
    // A second plan card under Plexora's (settings.html #settings_scimap_card):
    // SCIMAP Pro is a separate product with its own seat, which Single-cell
    // analysis needs. Read from the plugin's own routes (plugins/scimap/
    // server/licence.py), never from Plexora's licence; the card stays hidden
    // when the plugin is absent or SCIMAP Pro is not installed. Plexora's
    // Connect can save a SCIMAP Pro certificate too, so the card reads again
    // whenever Plexora's own card is drawn and when the window comes back.
    const SCIMAP_TIERS = {
        licensed: ["Licensed", "", "pro"],
        trial: ["Trial", "Trial", "pro"],
        grace: ["Licensed", "Renew soon", "warn"],
        expired: ["Not licensed", "Ended", "lapsed"],
        invalid: ["Not licensed", "Could not be verified", "lapsed"],
        unverifiable: ["Not licensed", "Needs a check online", "warn"],
        starter: ["Not licensed", "", "free"],
    };

    function ScimapLicenceSection() {
        this.busy = false;
    }

    ScimapLicenceSection.prototype.start = function () {
        el("settings_scimap_activate")?.addEventListener("click", () => {
            const key = el("settings_scimap_key");
            this.act("plugins/scimap/api/licence/activate", { credential: key ? key.value.trim() : "" });
        });
        el("settings_scimap_key")?.addEventListener("keydown", (event) => {
            if (event.key === "Enter") { event.preventDefault(); el("settings_scimap_activate")?.click(); }
        });
        el("settings_scimap_check")?.addEventListener("click", () => this.act("plugins/scimap/api/licence/check", {}));
        el("settings_scimap_remove")?.addEventListener("click", () => {
            const go = window.confirm("Remove the SCIMAP Pro licence from this computer? "
                + "Your seat is kept; the licence can be added again. Plexora's own licence is not affected.");
            if (go) this.act("plugins/scimap/api/licence/remove", {});
        });
        el("settings_scimap_file")?.addEventListener("change", (event) => this.upload(event.target));
        this.reload = () => this.load();
        if (typeof window.addEventListener === "function") window.addEventListener("focus", this.reload);
        document.addEventListener("plexora:license-drawn", this.reload);
        this.load();
    };

    ScimapLicenceSection.prototype.stop = function () {
        if (typeof window.removeEventListener === "function") window.removeEventListener("focus", this.reload);
        document.removeEventListener("plexora:license-drawn", this.reload);
    };

    ScimapLicenceSection.prototype.load = async function () {
        if (this.busy) return;
        let answer;
        try { answer = await getJson("plugins/scimap/api/status"); } catch (_) { return; }
        const status = answer && answer.success ? answer.status : null;
        // No plugin (404), or SCIMAP Pro not installed: there is no licence of it to manage here.
        if (!status || !status.install || !status.install.installed) { show(el("settings_scimap_card"), false); return; }
        this.draw(status.licence);
    };

    ScimapLicenceSection.prototype.act = async function (path, body) {
        if (this.busy) return;
        this.busy = true;
        this.error("");
        try {
            const answer = await postJson(path, body);
            if (!answer.ok || answer.success === false) { this.error(answer.message || answer.error || "That did not work."); return; }
            if (answer.licence) this.draw(answer.licence, path.endsWith("/check") ? "checked" : "");
            const key = el("settings_scimap_key");
            if (key && answer.licence && answer.licence.licensed) key.value = "";
        } catch (_) {
            this.error("Plexora could not be reached.");
        } finally {
            this.busy = false;
        }
    };

    ScimapLicenceSection.prototype.upload = async function (input) {
        const file = input.files && input.files[0];
        if (!file || this.busy) return;
        this.busy = true;
        this.error("");
        try {
            const form = new FormData();
            form.append("file", file);
            const answer = await fetch(plexoraUrl("plugins/scimap/api/licence/install"), { method: "POST", body: form }).then(readJson);
            if (!answer.ok || answer.success === false) this.error(answer.message || answer.error || "That file could not be used.");
            else if (answer.licence) this.draw(answer.licence);
        } catch (_) {
            this.error("Plexora could not be reached.");
        } finally {
            this.busy = false;
            input.value = "";
        }
    };

    ScimapLicenceSection.prototype.error = function (message) {
        const box = el("settings_scimap_error");
        text(box, message);
        show(box, Boolean(message));
    };

    ScimapLicenceSection.prototype.draw = function (lic, outcome) {
        const card = el("settings_scimap_card");
        if (!card || !lic) return;
        const [plan, status, tone] = SCIMAP_TIERS[lic.tier] || SCIMAP_TIERS.starter;
        card.dataset.tone = tone;
        text(el("settings_scimap_plan"), lic.licensed && lic.plan ? String(lic.plan).charAt(0).toUpperCase() + String(lic.plan).slice(1) : plan);
        const chip = el("settings_scimap_status");
        text(chip, status);
        show(chip, Boolean(status));
        const facts = [];
        const until = Number(lic.expires_at) || 0;
        if (lic.licensed && until) facts.push([lic.tier === "trial" ? "Trial ends" : "Valid until", day(until)]);
        if (lic.tier === "grace" && lic.grace_until) facts.push(["Analysis stops", day(lic.grace_until)]);
        if (lic.licensed && lic.limits) {
            facts.push(["Cells per analysis", lic.limits.max_cells ? Number(lic.limits.max_cells).toLocaleString() : "No limit"]);
        }
        const list = el("settings_scimap_facts");
        if (list) {
            list.replaceChildren(...facts.map(([label, value]) => {
                const row = document.createElement("div");
                const dt = document.createElement("dt");
                const dd = document.createElement("dd");
                dt.textContent = label;
                dd.textContent = value;
                row.append(dt, dd);
                return row;
            }));
            show(list, facts.length > 0);
        }
        text(el("settings_scimap_notes"), lic.licensed
            ? (outcome === "checked" ? "Checked: all good. " : "") + "Single-cell analysis is unlocked on this computer."
            : "A separate product with its own licence, which Single-cell analysis needs. "
              + "Connecting this device above also adds a SCIMAP Pro seat your account holds.");
        show(el("settings_scimap_add"), !lic.licensed);
        show(el("settings_scimap_remove"), Boolean(lic.licensed || ["expired", "invalid", "unverifiable"].includes(lic.tier)));
        const trial = el("settings_scimap_trial");
        if (trial && lic.trial_url) trial.href = lic.trial_url;
        show(card, true);
    };

    // -- Segment & Quantify --------------------------------------------------
    //
    // The formats a run writes (OME-TIFF or OME-Zarr masks, .h5ad or .csv
    // table) and the Python that runs it, from /settings/segquant. A radio
    // writes at once; the Python is written when the field is left.
    function SegquantSection() {}

    SegquantSection.prototype.start = function () {
        const bind = (name, key) => {
            for (const radio of document.querySelectorAll(`input[name="${name}"]`)) {
                radio.addEventListener("change", async () => {
                    if (!radio.checked) return;
                    this.draw(await postJson("settings/segquant", { [key]: radio.value }));
                });
            }
        };
        bind("settings_segquant_mask", "maskFormat");
        bind("settings_segquant_table", "tableFormat");
        const field = el("settings_segquant_python");
        if (field) {
            field.addEventListener("change", async () => {
                this.draw(await postJson("settings/segquant", { python: field.value.trim() }));
            });
        }
        getJson("settings/segquant").then((state) => this.draw(state));
    };

    SegquantSection.prototype.draw = function (state) {
        if (!state || state.error) return;
        for (const radio of document.querySelectorAll('input[name="settings_segquant_mask"]')) {
            radio.checked = radio.value === state.maskFormat;
        }
        for (const radio of document.querySelectorAll('input[name="settings_segquant_table"]')) {
            radio.checked = radio.value === state.tableFormat;
        }
        const field = el("settings_segquant_python");
        if (field && document.activeElement !== field) field.value = state.python || "";
    };

    // -- Pyramids -----------------------------------------------------------
    //
    // "Compress pyramid copies" (paths.compress_pyramids), from
    // /settings/pyramids: what the Import dialog's switch starts from, and
    // what an import nobody asked about makes. The tick writes it at once.
    function PyramidsSection() {}

    PyramidsSection.prototype.start = function () {
        const box = el("settings_pyramids_compress");
        if (!box) return;
        box.addEventListener("change", async () => {
            const wanted = box.checked;
            box.disabled = true;
            // Not saved: the tick goes back to what is in force.
            const answer = await postJson("settings/pyramids", { compress: wanted })
                .catch(() => ({ compress: !wanted }));
            this.draw(answer.ok === false ? { compress: !wanted } : answer);
        });
        getJson("settings/pyramids").then((state) => this.draw(state));
    };

    PyramidsSection.prototype.draw = function (state) {
        const box = el("settings_pyramids_compress");
        if (!box) return;
        box.disabled = false;
        if (state && typeof state.compress === "boolean") box.checked = state.compress;
    };

    // General: preferences for every project and notebook (services/viewerPrefs.js keeps them).
    function GeneralSection() {}

    GeneralSection.prototype.start = function () {
        // Settings > General: only the table's cells on the image (viewerPrefs.js `cells.table_only`).
        const onlyTable = el("settings_cells_table_only");
        const prefs = window.PlexoraViewerPrefs;
        if (onlyTable && prefs) {
            onlyTable.checked = prefs.cells().table_only;
            prefs.load().then(() => { onlyTable.checked = prefs.cells().table_only; });
            onlyTable.addEventListener("change", () => {
                prefs.set({ cells: { table_only: onlyTable.checked } });
                prefs.flush?.();
            });
        }
    };

    // Guided Tutorials: the switch for automatic offers, the browser, and a
    // reset of every tutorial's progress (services/tutorials.js does the work).
    function TutorialsSection() {}

    TutorialsSection.prototype.start = function () {
        const box = el("settings_tutorials_auto");
        const meta = el("settings_tutorials_meta");
        const api = () => window.PlexoraTutorials;
        if (box) {
            box.checked = (window.flaskVariables?.tutorials?.auto) !== false;
            box.addEventListener("change", async () => {
                box.disabled = true;
                try {
                    await api()?.setAuto(box.checked);
                } catch (error) {
                    box.checked = !box.checked;
                }
                box.disabled = false;
            });
        }
        el("settings_tutorials_browse")?.addEventListener("click", () => api()?.browse());
        el("settings_tutorials_reset")?.addEventListener("click", async () => {
            const ok = await window.PlexoraConfirm?.ask?.({
                title: "Reset tutorial progress?",
                body: "Every tutorial reads as new again, and each tool offers its tutorial once more. "
                    + "Your projects are not touched.",
                confirm: "Reset",
            });
            if (!ok) return;
            try {
                await api()?.reset();
                text(meta, "Tutorial progress was reset.");
            } catch (error) {
                text(meta, "The progress could not be reset.");
            }
        });
    };

    PlexoraPage.register(() => {
        const unwireRail = wireRail();
        if (el("settings_panel_general")) new GeneralSection().start();
        if (el("settings_panel_tutorials")) new TutorialsSection().start();
        if (el("settings_panel_advanced")) new AdvancedSection().start();
        if (el("settings_pyramids")) new PyramidsSection().start();
        if (el("settings_panel_segquant")) new SegquantSection().start();
        const scimapLicence = el("settings_scimap_card") ? new ScimapLicenceSection() : null;
        if (scimapLicence) scimapLicence.start();
        if (!el("settings_panel_data")) return unwireRail || null;
        if (el("settings_panel_nodes")) new NodesSection().start();
        let remotes = null;
        // The website's saved servers too: the page signs in to them itself
        // (services/webRemote.js).
        if (el("settings_panel_remotes") && el("settings_remotes_list")) {
            remotes = new RemotesSection();
            remotes.start();
        }
        let webdata = null;
        if (el("settings_panel_webdata")) {
            webdata = new WebDataSection();
            webdata.start();
        }
        if (el("settings_updates_check")) new UpdatesSection().start();
        if (el("settings_panel_telemetry")) new TelemetrySection().start();
        let license = null;
        if (el("settings_panel_license")) {
            license = new LicenseSection();
            license.start();
        }
        // The website has no data folder: its panel says where projects are.
        const section = el("settings_web_storage") ? null : new DataSection();
        if (section) section.start();
        else drawWebStorage();
        if (el("settings_locations")) new LocationsSection().start();
        // The migration poll is the one thing here that outlives the markup: it
        // reschedules itself, so leaving the Settings page mid-migration would
        // otherwise keep asking the server about a job on behalf of a panel that
        // is no longer on screen. The job itself is the server's and carries on;
        // reopening Settings picks it up again through watch().
        //
        // The remote-connection watch needs the same stop for the same reason:
        // the ssh processes belong to the server and keep running, so leaving
        // the page must drop the subscription, not the connection. Dropping it
        // is also what returns PlexoraRemotes to its resting state -- with no
        // active subscriber left, a settled connection is polled at nothing.
        //
        // Web data's own poll is the plainest of the three: it only ever runs
        // while a pin job is pending AND this tab is on screen, so leaving the
        // page (or just switching tabs) has already made it stop asking --
        // this only has to drop the timer that would otherwise fire once more.
        return () => {
            if (section) section.stop();
            if (scimapLicence) scimapLicence.stop();
            if (remotes) remotes.stop();
            if (webdata) webdata.stop();
            if (license) license.stop();
            if (unwireRail) unwireRail();
        };
    });
}());

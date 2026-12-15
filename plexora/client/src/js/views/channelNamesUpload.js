/**
 * channelNamesUpload.js -- naming the image's channels from a file the user has.
 *
 * A multiplexed image usually arrives with its channels called Channel_0 …
 * Channel_n, and the panel that says what they really are lives in a separate
 * CSV or spreadsheet. This is the way that list gets in. Nothing else in the
 * viewer can be trusted until it has: gating matches markers to channels BY
 * NAME, so an unnamed image is one where the marker names silently match
 * nothing.
 *
 * The flow is one dialog with three stages, because they are three answers to
 * the same question and moving between them must not lose the file:
 *
 *   source    which file, and where it is
 *   choose    which column in it (only when the file does not say by itself)
 *   mismatch  the count is wrong, so nothing was changed
 *
 * The server decides which stage comes next -- see POST /upload_channels in
 * server/routes/data_routes.py. This file never parses the file itself, and
 * cannot: what it sends is a path or the bytes, and the reading is the
 * server's.
 *
 * **Which machine, asked the way every other path field asks it.** This box
 * used to mean one machine and one only -- whichever Plexora happened to be
 * running on -- with Browse opening a dialog there, and an Upload button
 * appearing beside it when that was somewhere else. Two machines, and no way
 * to name a third: a marker list on the cluster a data node reaches had no way
 * in at all, which is the arrangement somebody most often has one in.
 *
 * So the box carries the machine chip every other path field does (see
 * views/machineChip.js, and services/dataLocation.js, whose vocabulary this
 * deliberately repeats), and what it settles is where the file is READ:
 *
 *   a disk the server can open   the path goes over as a path, exactly as it
 *                                always did, and the bytes never come here
 *   a data node                  the bytes are read through the node relay
 *                                and posted as an upload
 *   this computer, unattached    the browser's own bytes, through Upload…
 *
 * Reading through the node is worth it here and would not be for an image: a
 * marker list is a few kilobytes, so the round trip through this tab costs
 * nothing anybody can measure. That relay -- POST /fetch_file, reached through
 * PlexoraFileLocation.read -- is what makes the third case possible; its
 * absence is what an older comment here called "left undone deliberately".
 *
 * A <dialog> opened with showModal(), like requirementsModal.js and unlike
 * segmentationWait.js. A modal dialog is promoted to the top layer, ABOVE the
 * fullscreen element and its opaque ::backdrop, so this one is visible over a
 * fullscreened viewer without going through PopoverPortal. An ordinary
 * positioned element on <body> would not be.
 */
window.PlexoraChannelNames = (function () {
    "use strict";

    const TITLE = "Channel names";
    const SUBTITLE = "One name per channel, in the order the image stacks them. "
        + "CSV, TSV, TXT, XLSX or XLSM.";

    /**
     * The heading, saying WHICH image is being named.
     *
     * A project can have several: the reference image and any registered layer
     * with channels of its own, each with this same button on its card. The
     * bare title is right for the one case where there is nothing to
     * distinguish -- the reference image of a project with no layers -- and
     * ambiguous the moment there is a second panel on screen.
     */
    function title() {
        return session && session.label ? `${TITLE} -- ${session.label}` : TITLE;
    }

    //: The two answers, spelled as dataLocation.js spells them.
    const LOCAL = "local";
    const REMOTE = "remote";

    let dialog = null;
    //: The dialog's five fixed regions, held rather than looked up. A stage
    //: swaps what is inside them and never rebuilds them.
    let parts = null;
    //: The buttons the current stage put in the action row, so busy state can
    //: be applied to exactly them.
    let actionButtons = [];
    //: Whether a request is out. See submit().
    let busy = false;
    //: Unregisters the dialog as a drop zone (browsePicker.attachDropTarget).
    let detachDrop = null;
    //: Everything that survives a stage change. `path` above all: the user
    //: typed that once, and being sent back to an empty box because they
    //: ticked a checkbox would be the modal losing their work.
    let session = null;

    /**
     * Whether the machine running Plexora is a different machine from this one.
     *
     * The only question that decides whether Upload is worth offering. Asked
     * of PlexoraDataLocation, which is where every other data field asks it,
     * rather than of flaskVariables directly -- a registered client node is
     * itself proof and that folding lives in one place.
     */
    function serverIsElsewhere() {
        const location = window.PlexoraDataLocation;
        return Boolean(location && location.serverIsRemote());
    }

    /**
     * The machine Plexora is running on, as a place.
     *
     * Labelled the way the place picker labels it, so somebody who opens the
     * list from the chip does not find a second name for the machine the chip
     * was already showing.
     */
    function serverPlace() {
        return { id: "server", kind: "server", label: "This Plexora server",
                 node: null };
    }

    //: The data node `plexora connect` started on the browser's own machine,
    //: when there is one. It is what makes "this computer" nameable by path
    //: from a Plexora running elsewhere.
    function clientNodeName() {
        const location = window.PlexoraDataLocation;
        return (location && location.clientNode && location.clientNode()) || "";
    }

    /**
     * The node that has to be asked to read this file, "" when the server can
     * open it itself.
     *
     * The derivation everything else here hangs off, and the same one
     * dataLocation makes: a path is only ever a plain path when the machine
     * holding the file is the machine running Plexora, and every other
     * combination needs a node in between.
     */
    function nodeName() {
        if (session.where === LOCAL) {
            return serverIsElsewhere() ? clientNodeName() : "";
        }
        const place = session.place;
        if (!place || place.kind === "server") return "";
        // `registered_node` as well as `node`: a data node outlives the
        // Plexora that started it, so after a restart `node` is empty for a
        // machine that is up and answering. A files-only server has neither,
        // and is asked by its `sftp://` base, which `/fetch_file` and the
        // listing routes read over its SFTP connection.
        return place.node || place.registered_node
            || (place.files && place.files.base) || "";
    }

    /** Whether what is in the box is a path this server can open unaided. */
    function plainPath() {
        if (session.where === LOCAL) return !serverIsElsewhere();
        return Boolean(session.place) && session.place.kind === "server";
    }

    /** A file on another machine, fetched as bytes this dialog can post. */
    function readOn(node, path) {
        const layer = window.PlexoraFileLocation;
        if (!layer || !layer.read) {
            return Promise.reject(new Error(
                "This page cannot read files on another machine."));
        }
        return layer.read(node, path);
    }

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    //: Every number on the picker is a small one, and "1 names" beside "2
    //: channels" reads as a bug in the line that is meant to be settling the
    //: user's doubt about the file.
    function plural(count, word) {
        return `${count} ${word}${count === 1 ? "" : "s"}`;
    }

    function button(className, text, onClick) {
        const node = el("button", className, text);
        node.type = "button";
        node.addEventListener("click", onClick);
        return node;
    }

    // ---------------------------------------------------------------- shell

    function buildDialog() {
        const node = el("dialog", "channel-names-modal");
        const form = el("form", "channel-names-form");
        // method="dialog" so Enter inside a field closes rather than
        // submitting to the page's URL; every real action is a button below.
        form.method = "dialog";
        parts = {
            title: el("h2", "channel-names-title", title()),
            subtitle: el("p", "channel-names-subtitle", SUBTITLE),
            body: el("div", "channel-names-body"),
            error: el("div", "channel-names-error"),
            actions: el("div", "channel-names-actions"),
        };
        parts.error.setAttribute("role", "alert");
        parts.error.hidden = true;
        // The way out is an X in the corner at every stage, as on every
        // Plexora dialog, and never a Cancel or Close among the stage's
        // buttons: those are what the stage asks, and leaving is not one of
        // its answers.
        const head = el("div", "channel-names-head");
        const heading = el("div", "channel-names-heading");
        heading.append(parts.title, parts.subtitle);
        const closer = button("plx-picker-close channel-names-close", "", close);
        closer.title = "Close";
        closer.setAttribute("aria-label", "Close");
        const glyph = el("span", "fas fa-xmark");
        glyph.setAttribute("aria-hidden", "true");
        closer.appendChild(glyph);
        head.append(heading, closer);
        form.append(head, parts.body, parts.error, parts.actions);
        node.appendChild(form);
        document.body.appendChild(node);
        listenForDrops(node);
        return node;
    }

    /**
     * The whole dialog takes a file dropped on it, and a drop LOADS it.
     *
     * Its one path row used to be the only drop target, and only filled the
     * box: a markers.csv let go anywhere else -- on the title, the hint, the
     * buttons, the next stage -- was claimed by nothing and fell through to
     * the Import dialog, which opened over this one and read the channel list
     * as a sample. Now the dialog is the target from edge to edge, at every
     * stage that can take a file, and a drop is a Load.
     */
    function listenForDrops(node) {
        if (typeof attachDropTarget === "function") {
            detachDrop = attachDropTarget(node, {
                filter: "channels", mode: "file", count: "one",
                several: "Drop one file: the channel names of one image.",
                enabled: () => Boolean(session) && !busy,
                accepts: () => (session.stage === "choose"
                    ? "Press “Choose a different file” first." : true),
                onOver: (lit, state) => {
                    if (!parts) return;
                    parts.subtitle.textContent = lit && state === "over"
                        ? "Drop to load it." : session.subtitle;
                },
                onDrop: (path) => dropped(path),
            });
        }
        // A browser tab gets the BYTES of a dropped file, never its path --
        // which is all this dialog needs for a list of a few kilobytes. The
        // desktop app's drop arrives as a path, above, and is left to it.
        node.addEventListener("dragover", (event) => {
            if (window.PlexoraDesktop || !hasFiles(event)) return;
            event.preventDefault();
            event.stopPropagation();
            node.classList.toggle("is-drop-over", session?.stage !== "choose");
        });
        node.addEventListener("dragleave", (event) => {
            if (!node.contains(event.relatedTarget)) node.classList.remove("is-drop-over");
        });
        node.addEventListener("drop", (event) => {
            if (window.PlexoraDesktop || !hasFiles(event)) return;
            event.preventDefault();
            event.stopPropagation();
            node.classList.remove("is-drop-over");
            const file = event.dataTransfer.files[0];
            if (!file || !session || busy || session.stage === "choose") return;
            if (session.stage !== "source") renderSource();
            session.file = file;
            session.path = "";
            session.description = null;
            submit();
        });
    }

    function hasFiles(event) {
        const types = event.dataTransfer && event.dataTransfer.types;
        return Boolean(types) && Array.from(types).includes("Files");
    }

    /** A path dropped on the dialog: back to the file stage if a mismatch is
     *  up, then exactly what typing it and pressing Load does. */
    function dropped(path) {
        if (!session || busy) return;
        if (session.stage !== "source") renderSource();
        session.take?.(path);
    }

    /** Replace the stage: its heading, its body, and its buttons, together.
     *  One call rather than three, because a stage that changed its body and
     *  kept the previous stage's buttons is the failure mode worth designing
     *  out -- "Use this column" left over on the mismatch screen would apply
     *  the column that just failed. */
    function stage({ name, title, subtitle, body, actions }) {
        session.stage = name;
        session.subtitle = subtitle;
        parts.title.textContent = title;
        parts.subtitle.textContent = subtitle;
        parts.body.replaceChildren(...body);
        parts.actions.replaceChildren(...actions);
        actionButtons = actions;
        clearError();
    }

    function showError(message) {
        // A successful rename closes the dialog from inside the same try, so
        // anything thrown after that has nowhere to be shown. Reported to the
        // console rather than swallowed silently.
        if (!parts) {
            console.error("channelNamesUpload:", message);
            return;
        }
        parts.error.textContent = message;
        parts.error.hidden = false;
    }

    function clearError() {
        if (!parts) return;
        parts.error.hidden = true;
        parts.error.textContent = "";
    }

    function setBusy(busy) {
        actionButtons.forEach((node) => { node.disabled = busy; });
    }

    function close() {
        detachDrop?.();
        detachDrop = null;
        if (!dialog) {
            // `apply` without a dialog: nothing on screen, only the session.
            session = null;
            busy = false;
            return;
        }
        dialog.close();
        dialog.remove();
        dialog = null;
        parts = null;
        actionButtons = [];
        session = null;
        busy = false;
    }

    // ------------------------------------------------------------- the post

    /** The chosen file, restated. Every request carries it: the server holds
     *  nothing between calls, which is what keeps a re-read from picking up a
     *  file that was edited since the preview was drawn.
     *
     *  One of the two, never both -- `_channel_file_source` prefers the upload
     *  and would quietly ignore a path sent beside it, so sending both would
     *  make the wrong one look like it had been read. */
    function formData(extra) {
        const form = new FormData();
        form.append("datasource", session.datasource);
        //: Which image of that project. Absent for the reference image, which
        //: is what the route reads as "the one this project IS".
        if (session.layer) form.append("layer", session.layer);
        if (session.file) form.append("file", session.file);
        else form.append("path", session.path);
        Object.keys(extra || {}).forEach((key) => form.append(key, extra[key]));
        return form;
    }

    async function submit(extra) {
        // The stages' own controls stay live while a request is out -- "Load"
        // sits in the body rather than the action row, and the file picker
        // fires on change with nothing to click twice. One flag is a surer
        // guard against a second upload than greying three scattered buttons,
        // and it survives a stage swapping the action row underneath it.
        if (busy) return;
        busy = true;
        setBusy(true);
        clearError();
        // The dialog can be closed (or another opened) while this is out.
        // Closing does not stop the server applying the names, so a success
        // is still handed to this session's caller; anything else for a
        // session that is gone is dropped, not drawn on the next one.
        const mine = session;
        const task = window.PlexoraStatus?.begin?.("Channel names");
        try {
            const response = await fetch(plexoraUrl("upload_channels"), {
                method: "POST",
                body: formData(extra),
            });
            const result = await response.json();
            if (result.success) {
                task?.done?.();
                if (session !== mine) {
                    mine.onApplied(result.names || []);
                    return;
                }
                return applied(result.names || [], result.table);
            }
            if (session !== mine) {
                task?.done?.();
                return;
            }
            // Neither of these is a failure -- they are the server asking for
            // one more thing, or reporting a file that does not fit. Both get
            // a stage; only a real error gets the red line.
            if (result.needs_column) {
                task?.done?.();
                ensureDialog();
                return renderChoose(result);
            }
            if (result.mismatch) {
                task?.done?.();
                ensureDialog();
                return renderMismatch(result);
            }
            throw new Error(result.error || "That file could not be read.");
        } catch (error) {
            task?.fail?.("Channel names");
            if (session !== mine) {
                console.error("channelNamesUpload:", error.message || error);
                return;
            }
            if (session && !dialog) {
                // Applied without a dialog and refused: the dialog, on the
                // file it was given, with the server's reason under it.
                ensureDialog();
                renderSource();
            }
            showError(error.message || "That file could not be read.");
        } finally {
            // A newer session's upload may be the one out now.
            if (session === mine || session === null) {
                busy = false;
                setBusy(false);
            }
        }
    }

    /** The image's names are in. When the cell table still calls some of
     *  its markers by the old names, the dialog stays open to offer the same
     *  rename for the table (renderTable); otherwise it closes. */
    function applied(names, table) {
        const onApplied = session.onApplied;
        if (!table) {
            close();
            onApplied(names);
            return;
        }
        onApplied(names);
        ensureDialog();
        renderTable(table);
    }

    // ------------------------------------------------------- stage: source

    function renderSource() {
        const path = el("div", "channel-names-path");
        const label = el("label", "channel-names-path-label", "Path to the file");
        label.htmlFor = "channel_names_path";
        const row = el("div", "import-field-row");
        const input = el("input", "form-control");
        input.type = "text";
        input.id = "channel_names_path";
        input.autocomplete = "off";
        input.spellcheck = false;
        input.placeholder = "/path/to/markers.csv";
        const browse = el("button", "browse-button", "Browse…");
        browse.type = "button";
        // Which machine's dialog to open, asked at CLICK time rather than
        // wired once: the chip below can be changed long after this button
        // was built, and then the same button means a different filesystem.
        // Absent when browsePicker.js has not loaded, and silent about it: the
        // box beside it still works by hand, which is what that helper's own
        // fallback amounts to anyway.
        if (typeof attachBrowseButton === "function") {
            attachBrowseButton(browse, input, {
                mode: "file",
                filter: "channels",
                node: () => nodeName() || null,
                // The whole dialog is the drop target (listenForDrops), and a
                // drop there loads the file rather than only filling this box.
                drop: false,
                // A file picked in the browser is a file chosen: it loads at
                // once, as a drop does, with nothing more to press.
                onPicked: () => { load.hidden = true; loadChosen(); },
            });
        }
        // Only for a path typed into the box, where the user decides when
        // it is complete. Hidden until there is one.
        const load = button("btn btn-primary channel-names-load", "Load",
                            () => loadChosen());
        load.disabled = true;
        load.hidden = true;

        //: One line under the row, for the waits and the failures. The error
        //: region above the actions is for what the SERVER said about the
        //: file; this is for what happened getting hold of it.
        const status = el("div", "data-location-status");
        const hint = el("p", "field-hint");

        // Sending the bytes -- the one thing a browser can do that naming a
        // path cannot. Built only where it can ever be the answer, so that a
        // desktop launch has exactly one way in: there, Browse opens a native
        // dialog on the machine that is also running the server, and a second
        // control beside it would be two spellings of one act.
        let chooser = null;
        let upload = null;
        if (serverIsElsewhere()) {
            chooser = el("input");
            chooser.type = "file";
            chooser.accept = ".csv,.tsv,.txt,.xlsx,.xlsm";
            chooser.hidden = true;
            // This row asks which machine in its own chip. Without the
            // opt-out the shared layer (services/fileLocation.js) asks again
            // in a modal, so pressing Upload would mean answering one
            // question twice in two shapes.
            chooser.setAttribute("data-file-location", "local");
            chooser.addEventListener("change", () => {
                const chosen = chooser.files && chooser.files[0];
                if (!chosen) return;
                session.file = chosen;
                session.path = "";
                session.description = null;
                submit();
            });
            upload = button("browse-button", "Upload…", () => chooser.click());
        }

        row.append(input, browse);
        if (upload) row.append(upload, chooser);
        row.append(load);
        path.append(label, row, status, hint);

        // "Which machine is this file on?", asked as every other path field
        // in Plexora asks it: a chip at the front of the box, whose menu
        // lists the machines. Rebuilt with the stage; the machine itself is
        // held on the session, so coming back for another file keeps it.
        const Chip = window.PlexoraMachineChip;
        const chip = Chip ? Chip.create({
            current: () => ({ where: session.where, place: session.place }),
            onPick: (where, place) => {
                session.decided = true;
                choose(where, place);
                if (!input.disabled) input.focus();
            },
            what: "the marker list",
        }) : null;
        if (chip) Chip.wrap(input, chip);

        function choose(where, place) {
            session.where = where;
            session.place = where === REMOTE ? (place || null) : null;
            // What was in the box described another machine's filesystem, and
            // a path that means something over there means nothing here -- so
            // it goes, rather than sitting in the box looking answered.
            session.path = "";
            session.file = null;
            session.description = null;
            input.value = "";
            input.classList.remove("is-invalid");
            load.disabled = true;
            load.hidden = true;
            if (parts) clearError();
            paint();
        }

        /** The machine currently chosen, as somebody would say it. */
        function machine() {
            if (session.where === LOCAL) return "this computer";
            return session.place ? session.place.label : "";
        }

        function hintText(detached) {
            if (session.where === REMOTE && !session.place) {
                return "Choose the machine this file is on.";
            }
            if (detached) {
                return "Plexora is running elsewhere and cannot read paths on "
                       + "this computer — send the file with Upload… instead.";
            }
            if (plainPath()) {
                return serverIsElsewhere()
                    ? "The box and Browse mean the machine running Plexora, "
                      + "where the file usually sits beside the image."
                    : "The box and Browse mean this computer, which is also "
                      + "the machine running Plexora.";
            }
            return `The box and Browse mean ${machine()}, and Plexora reads `
                   + "the file from there.";
        }

        function paint() {
            if (chip) chip.paint();

            // With nothing that can read a path on the chosen machine, the box
            // stops pretending to take one -- and Browse with it, which would
            // otherwise open a dialog on a machine nobody chose.
            const detached = !plainPath() && !nodeName();
            input.disabled = detached;
            browse.disabled = detached;
            if (upload) upload.hidden = !(detached && session.where === LOCAL);
            hint.textContent = hintText(detached);
        }

        /**
         * Read the named file and hand it to the server.
         *
         * Two shapes, decided by which machine holds it. A path the server can
         * open goes over as a path, exactly as it always did, and a file on a
         * cluster never touches this browser. A file on a data node is fetched
         * through the relay and posted as bytes, because the server has no
         * path for it -- affordable only because a marker list is kilobytes,
         * which is why the same trick would be wrong for the image.
         */
        async function loadChosen() {
            const value = input.value.trim();
            if (!value || busy) return;
            session.description = null;
            session.path = value;
            if (plainPath()) {
                session.file = null;
                return submit();
            }
            const node = nodeName();
            if (!node) return;

            busy = true;
            setBusy(true);
            load.disabled = true;
            clearError();
            status.className = "data-location-status is-busy";
            status.textContent = `Reading from ${machine()}…`;
            const task = window.PlexoraStatus?.begin?.("Channel names");
            let file;
            try {
                file = await readOn(node, value);
            } catch (error) {
                task?.fail?.("Channel names");
                busy = false;
                setBusy(false);
                if (!session) return;
                status.className = "data-location-status";
                status.textContent = "";
                load.disabled = false;
                showError(error.message || "That file could not be read.");
                return;
            }
            busy = false;
            setBusy(false);
            task?.done?.();
            // Closed while the read was out. Nothing to hand the bytes to, and
            // `session` is gone -- so this stops rather than throwing into a
            // dialog that is no longer on screen.
            if (!session) return;
            status.className = "data-location-status";
            status.textContent = "";
            session.file = file;
            submit();
        }

        /**
         * A file dropped from this computer's Explorer or Finder: it is on
         * this computer, whatever the chip said, so the chip moves to Local
         * first. Then Load -- through the node that can read it when
         * Plexora runs elsewhere, or as bytes the desktop app reads here
         * when there is no such node.
         */
        session.take = async (value) => {
            session.decided = true;
            if (session.where !== LOCAL) choose(LOCAL, null);
            input.value = value;
            input.classList.remove("is-invalid");
            if (plainPath() || nodeName()) return loadChosen();
            const desktop = window.PlexoraDesktop;
            if (!desktop || !desktop.fileFromPath) {
                showError("Plexora is running elsewhere and cannot read paths on "
                          + "this computer — send the file with Upload… instead.");
                return;
            }
            try {
                session.file = await desktop.fileFromPath(value);
            } catch (error) {
                showError(error.message || "That file could not be read.");
                return;
            }
            if (!session) return;
            session.path = "";
            session.description = null;
            submit();
        };

        /**
         * A machine that is already connected, offered once the list of
         * machines is known: connecting one is how somebody says where their
         * data is. Only onto a box still on this computer and untouched --
         * not over a hand on the chip, a typed path, or the server a remote
         * session opens on, which is where the image is.
         */
        session.adopt = (place) => {
            if (session.decided || session.where !== LOCAL || input.value.trim()) return;
            choose(REMOTE, place);
        };

        paint();
        // The path the last attempt used, so a file that came back as the
        // wrong column or the wrong count is one edit away rather than one
        // re-typed cluster path away. Armed without re-checking: the chip
        // has not moved since it was loaded, so the machine that could read it
        // then can read it now.
        if (session.path) {
            input.value = session.path;
            load.disabled = false;
            load.hidden = false;
        }

        // Live existence check, exactly as the home page's path box does it --
        // a typo in a long cluster path is otherwise only reported after the
        // upload, by a message about a file the user is sure exists.
        let checkId = 0;
        input.addEventListener("input", async () => {
            const value = input.value.trim();
            if (value) session.decided = true;
            input.classList.remove("is-invalid");
            load.disabled = true;
            load.hidden = !value;
            if (!value) return;
            // Only this server's own filesystem can be checked from here. A
            // path on another machine is checked by the read that follows --
            // the alternative is a stat relayed to a cluster per keystroke,
            // for a box somebody is going to press Load on anyway.
            if (!plainPath()) {
                load.disabled = !nodeName();
                return;
            }
            const id = ++checkId;
            try {
                const response = await fetch(plexoraUrl("check_file_existence"), {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ path: value }),
                });
                const exists = await response.json();
                if (id !== checkId) return;
                input.classList.toggle("is-invalid", !exists);
                load.disabled = !exists;
            } catch (error) {
                if (id === checkId) input.classList.add("is-invalid");
            }
        });
        input.addEventListener("keydown", (event) => {
            if (event.key === "Enter" && !load.disabled) {
                event.preventDefault();
                load.click();
            }
        });

        stage({
            name: "source",
            title: title(),
            subtitle: SUBTITLE,
            body: [path],
            actions: [],
        });
        input.focus();
    }

    // ------------------------------------------------------- stage: choose

    /** How many names the current answer would produce.
     *
     *  Computed here rather than asked for, so ticking the checkbox is
     *  instant and cannot be answered against a file the server re-read in
     *  the meantime. It mirrors channel_file.names() exactly: empty cells do
     *  not count, and the header row comes off the top only if it has
     *  anything in this column. */
    function nameCount(description, column, hasHeader) {
        const entry = description.columns[column];
        if (!entry) return 0;
        return entry.nonempty - (hasHeader && entry.header ? 1 : 0);
    }

    function columnLabel(description, column, hasHeader) {
        const entry = description.columns[column];
        const named = hasHeader && entry.header;
        return named ? entry.header : `Column ${column + 1}`;
    }

    function renderChoose(description) {
        session.description = description;
        // Only ever a starting point. The server guesses a header when
        // dropping the first row is what makes some column come out at the
        // channel count -- a reading, not a fact about the file.
        let hasHeader = Boolean(description.header_guess);
        let column = 0;

        const check = el("label", "channel-names-check");
        const box = el("input");
        box.type = "checkbox";
        box.checked = hasHeader;
        check.append(box, el("span", null, "File contains column headers"));

        const field = el("div", "channel-names-field");
        const selectLabel = el("label", null, "Channel name column");
        selectLabel.htmlFor = "channel_names_column";
        const select = el("select", "form-select");
        select.id = "channel_names_column";
        field.append(selectLabel, select);

        const preview = el("div", "channel-names-preview-wrap");
        const note = el("p", "channel-names-preview-note");
        const count = el("p", "channel-names-count");

        function paintSelect() {
            select.replaceChildren();
            description.columns.forEach((entry) => {
                const names = nameCount(description, entry.index, hasHeader);
                const option = new Option(
                    `${columnLabel(description, entry.index, hasHeader)} — ${plural(names, "name")}`,
                    String(entry.index));
                select.append(option);
            });
            select.value = String(column);
        }

        function paintPreview() {
            const table = el("table", "channel-names-preview");
            const shown = description.preview;
            const width = Math.max(0, ...shown.map((row) => row.length));

            const head = el("tr");
            for (let index = 0; index < width; index += 1) {
                const cell = el("th", null, columnLabel(description, index, hasHeader));
                cell.classList.toggle("is-selected", index === column);
                head.appendChild(cell);
            }
            const thead = el("thead");
            thead.appendChild(head);
            table.appendChild(thead);

            const body = el("tbody");
            // The header row is a label once the box is ticked, and it is
            // already drawn as one above -- leaving it in the body too would
            // show it twice and make the preview disagree with the count.
            shown.slice(hasHeader ? 1 : 0).forEach((row) => {
                const tr = el("tr");
                for (let index = 0; index < width; index += 1) {
                    const cell = el("td", null, row[index] || "");
                    cell.classList.toggle("is-selected", index === column);
                    tr.appendChild(cell);
                }
                body.appendChild(tr);
            });
            table.appendChild(body);
            preview.replaceChildren(table);

            const total = description.column_count;
            const shownColumns = Math.min(total, description.preview_columns);
            note.textContent = total > shownColumns
                ? `First ${shown.length} rows, first ${shownColumns} of ${total} columns — scroll sideways for more.`
                : `First ${shown.length} rows of ${description.row_count}.`;
            // The one case the preview cannot show what was picked. Said
            // plainly rather than left as a table with no highlight in it.
            if (column >= shownColumns) {
                note.textContent += ` ${columnLabel(description, column, hasHeader)} is past the preview.`;
            }
        }

        function paintCount() {
            const names = nameCount(description, column, hasHeader);
            const channels = description.channel_count;
            count.textContent = names === channels
                ? `${plural(names, "name")} — one for each of this image's ${plural(channels, "channel")}.`
                : `${plural(names, "name")}, but this image has ${plural(channels, "channel")}.`;
            count.classList.toggle("is-mismatch", names !== channels);
        }

        function repaint() {
            paintSelect();
            paintPreview();
            paintCount();
        }

        box.addEventListener("change", () => {
            hasHeader = box.checked;
            repaint();
        });
        select.addEventListener("change", () => {
            column = Number(select.value);
            paintPreview();
            paintCount();
        });

        repaint();

        const columnsNote = description.columns_truncated
            ? [el("p", "field-hint",
                `Only the first ${description.columns.length} columns are offered.`)]
            : [];

        stage({
            name: "choose",
            title: "Which column has the channel names?",
            subtitle: `${description.filename} has ${description.column_count} columns. `
                + `This image has ${description.channel_count} channels.`,
            body: [check, field, preview, note, ...columnsNote, count],
            actions: [
                button("btn btn-secondary", "Choose a different file", renderSource),
                button("btn btn-primary", "Use this column", () => submit({
                    column: String(column),
                    has_header: hasHeader ? "true" : "false",
                })),
            ],
        });
    }

    // ----------------------------------------------------- stage: mismatch

    /**
     * The count is wrong, so nothing happened.
     *
     * Stated as two numbers rather than as an error, because it is nearly
     * always the right kind of file for the wrong image -- a panel list from
     * the run next door. Partially applying it was never an option: an image
     * whose first thirty channels are named and whose last ten are still
     * Channel_30 looks named, and every wrong name in it would be believed by
     * gating.
     */
    function renderMismatch(result) {
        const summary = el("div", "channel-names-mismatch");
        const counts = el("div", "channel-names-mismatch-counts");
        // The number and its noun are two elements, not one sentence: the
        // number is set large and read first, and the noun under it is what
        // says which of the two it is.
        [
            [result.marker_count, "name", "in the file"],
            [result.channel_count, "channel", "in the image"],
        ].forEach(([value, noun, where]) => {
            const box = el("div", "channel-names-mismatch-count");
            box.append(
                el("span", "channel-names-mismatch-value", String(value)),
                el("span", "channel-names-mismatch-label",
                   `${noun}${value === 1 ? "" : "s"} ${where}`));
            counts.appendChild(box);
        });
        summary.appendChild(counts);
        summary.appendChild(el("p", "channel-names-note",
            "Nothing was changed. Upload a file with one name per channel, in the "
            + "order the image stacks them."));

        // Back to the picker only when there was one. Arriving here from a
        // single-column file means there was never a column to reconsider,
        // and the only useful move is a different file.
        const back = session.description
            ? [button("btn btn-secondary", "Back to columns",
                () => renderChoose(session.description))]
            : [];

        stage({
            name: "mismatch",
            title: "That file does not match this image",
            subtitle: result.filename
                ? `Read from ${result.filename}.`
                : "Read from the file you chose.",
            body: [summary],
            actions: [
                ...back,
                button("btn btn-primary", "Choose a different file", renderSource),
            ],
        });
    }

    // -------------------------------------------------------- stage: table

    /**
     * The image is renamed; the cell table can follow.
     *
     * Gating matches markers to channels by name, so a renamed image beside
     * a table still on the old names matches nothing. The server worked out
     * what each table marker becomes (server/models/marker_names.py
     * plan_from_channels) and how it knows: the marker's channel index, the
     * same name, its place in the full panel (`uns["all_markers"]`, which is
     * what keeps a table that left markers out from being renamed by
     * position), or a name that differs only in case. That reasoning is shown
     * row by row, and nothing is written to the file until it is accepted.
     */
    function renderTable(table) {
        const changed = (table.rows || []).filter((row) => row.changed);
        const body = [];

        const wrap = el("div", "channel-names-preview-wrap channel-names-table-wrap");
        const grid = el("table", "channel-names-preview");
        const head = el("tr");
        ["In the table", "Becomes", "Matched by"].forEach((text) => head.appendChild(el("th", null, text)));
        const thead = el("thead");
        thead.appendChild(head);
        const tbody = el("tbody");
        changed.forEach((row) => {
            const tr = el("tr");
            tr.append(el("td", null, row.marker), el("td", "is-selected", row.new),
                      el("td", null, row.how));
            tbody.appendChild(tr);
        });
        grid.append(thead, tbody);
        wrap.appendChild(grid);
        body.push(wrap);

        const unmatched = table.unmatched || [];
        const same = (table.rows || []).length - changed.length - unmatched.length;
        const notes = [];
        if (same > 0) notes.push(`${plural(same, "marker")} already ${same === 1 ? "has" : "have"} the new name.`);
        if (unmatched.length) {
            const list = unmatched.slice(0, 6).join(", ")
                + (unmatched.length > 6 ? ` and ${unmatched.length - 6} more` : "");
            notes.push(`${plural(unmatched.length, "marker")} matched no channel and keep `
                + `${unmatched.length === 1 ? "its name" : "their names"}: ${list}.`);
        }
        if ((table.shared || []).length) {
            notes.push(`${table.file} is also the table of ${listWords(table.shared)}; `
                + "their markers are renamed too.");
        }
        if (table.writable) {
            notes.push(`Written into ${table.file} itself. Gates set on these markers move with them.`);
        }
        notes.forEach((text) => body.push(el("p", "channel-names-note", text)));

        const actions = [];
        const problems = table.problems || [];
        if (!table.writable) {
            actions.push(button("btn btn-primary", "Done", close));
        } else {
            actions.push(button("btn btn-secondary", "Keep the table’s names", close));
            const go = button("btn btn-primary", "Rename in the table", () => renameTable(table));
            go.disabled = problems.length > 0;
            actions.push(go);
        }

        stage({
            name: "table",
            title: "Rename the markers in the cell table too?",
            subtitle: `The image’s channels are renamed. ${table.file} still calls `
                + `${plural(changed.length, "marker")} by the old ${changed.length === 1 ? "name" : "names"}, `
                + "so gating no longer matches them to the image.",
            body,
            actions,
        });
        // Why it cannot be written, in the dialog's own error line.
        if (!table.writable && table.why) showError(table.why);
        else if (problems.length) showError(problems.join(" "));
    }

    function listWords(items) {
        if (items.length <= 1) return items.join("");
        if (items.length > 4) return `${items.slice(0, 3).join(", ")} and ${items.length - 3} more`;
        return `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
    }

    async function renameTable(table) {
        if (busy) return;
        busy = true;
        setBusy(true);
        clearError();
        const mine = session;
        const task = window.PlexoraStatus?.begin?.("Marker names");
        try {
            const response = await fetch(plexoraUrl("rename_table_markers"), {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ datasource: mine.datasource, mapping: table.mapping }),
            });
            const result = await response.json();
            if (!result.success) throw new Error(result.error || "The table could not be renamed.");
            task?.done?.();
            const onTableRenamed = mine.onTableRenamed;
            close();
            onTableRenamed(result);
        } catch (error) {
            task?.fail?.("Marker names");
            if (session === mine) showError(error.message || "The table could not be renamed.");
        } finally {
            if (session === mine) {
                busy = false;
                setBusy(false);
            }
        }
    }

    // ----------------------------------------------------------------- open

    /**
     * Ask for a channel-name file and apply it.
     *
     * @param options.datasource the project whose channels are being renamed
     * @param options.layer      a registered layer of that project, when it is
     *                           the layer's channels being named rather than
     *                           the reference image's
     * @param options.label      what to call it in the heading, when there is
     *                           more than one panel this could have come from
     * @param options.onApplied  called with the applied names, in imageData
     *                           order, once the server has accepted them; the
     *                           caller decides what to do about a page that is
     *                           now showing the old ones
     * @param options.path       a file to load at once, as a drop on the
     *                           dialog does
     * @param options.onTableRenamed called after the cell table's markers were
     *                           renamed to follow (the table stage); reloads
     *                           the page when absent
     */
    function open(options) {
        startSession(options);
        dialog = buildDialog();
        // Escape is a plain way out at every stage. Nothing here is saved
        // half-way -- the server applies a whole list or none of it -- so
        // there is no state to warn about losing.
        dialog.addEventListener("cancel", close);
        renderSource();
        dialog.showModal();
        if (options.path) session.take(options.path);
        // Once per dialog, not per stage: an answer that arrives after the
        // user has gone back for another file still lands on that box.
        const asked = session;
        window.PlexoraDataLocation?.whenConnected?.((place) => {
            if (session === asked && session.stage === "source") session.adopt?.(place);
        });
    }

    /**
     * Apply a channel list with no dialog: a markers.csv dropped on the
     * viewer, already read by the server's drop plan. The dialog appears only
     * when the server has something to ask -- which column, or a count that
     * does not fit -- or a reason it refused, and then exactly as `open`
     * draws it.
     *
     * @param options as `open`, plus `path` (required) and the plan's
     *   `column`/`hasHeader` when it read them.
     * @returns a promise that settles when the request has.
     */
    function apply(options) {
        startSession(options);
        session.path = options.path || "";
        const extra = {};
        if (options.column !== undefined && options.column !== null && options.column !== "") {
            extra.column = String(options.column);
            extra.has_header = options.hasHeader ? "true" : "false";
        }
        return submit(extra);
    }

    function ensureDialog() {
        if (dialog) return;
        dialog = buildDialog();
        dialog.addEventListener("cancel", close);
        dialog.showModal();
    }

    function startSession(options) {
        close();
        session = {
            datasource: options.datasource,
            layer: options.layer || "",
            label: options.label || "",
            onApplied: options.onApplied || function () {},
            //: After the cell table's markers were renamed in the file. The
            //: table's columns are what the page was built from, so the
            //: default is to load the page again (the server has re-read it).
            onTableRenamed: options.onTableRenamed || function () { window.location.reload(); },
            path: "",
            //: A file staged from this computer, when the server is on
            //: another one. Held across stages for the same reason `path` is:
            //: picking a column must not mean choosing the file again.
            file: null,
            description: null,
            //: Which machine the box means, and which one Remote is. Opened on
            //: whichever side submits the box the way this dialog always has
            //: -- the server's own disk -- until a connected machine is known
            //: (`adopt`). Held on the session so that going back for a
            //: different file lands on the machine the last one came from.
            where: serverIsElsewhere() ? REMOTE : LOCAL,
            place: serverIsElsewhere() ? serverPlace() : null,
            //: Whether the machine has been settled by hand, a typed path or
            //: a drop. Until it has, a connected machine may be adopted.
            decided: false,
            //: Set by renderSource: move an untouched box to a connected
            //: machine.
            adopt: null,
            //: Which stage is on screen ("source", "choose", "mismatch", "table") and
            //: its subtitle, for the drop zone to refuse and restore by.
            stage: "",
            subtitle: SUBTITLE,
            //: Set by renderSource: load a path as if typed and Loaded.
            take: null,
        };
    }

    return { open, apply };
})();

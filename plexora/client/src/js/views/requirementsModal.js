/**
 * requirementsModal.js -- asking for what a plugin needs and the project lacks.
 *
 * A plugin declares its requirements (plexora/api/plugin.py's Requires); the
 * server works out which are unmet and hands over a list of typed descriptors.
 * This renders a form from that list and posts the answers back, which the
 * server stores on the project -- so the next plugin wanting the same thing
 * never asks again.
 *
 * Core knows nothing about any particular plugin here. Every field is built
 * from a requirement's `kind`, which is why adding a requirement to a plugin
 * needs no change in this file.
 *
 * Three properties the design turns on:
 *
 * - **Nothing already answered is shown.** A requirement the user has answered
 *   is absent from the payload rather than rendered as a filled-in field, so
 *   they are never asked to re-confirm what they already gave.
 * - **A guess is not an answer.** Most of a conventionally-named table is
 *   filled in by the column predictor, and those arrive in `confirm`:
 *   prefilled, shown once, and never again once saved. Without this tier the
 *   first launch of a tool would run silently on five guesses, which is what a
 *   well-named file used to produce.
 * - **It loops.** Attaching a data file makes new questions askable (which
 *   column is the cell id — meaningless before there were columns), so after
 *   each save it re-asks the server what remains and re-renders. That is why
 *   the server reports roles and markers only once a table exists.
 */
window.PlexoraRequirements = (function () {
    let openDialog = null;
    //: The `collect` whose form is up: {datasource, dialog, promise, close}.
    let openAsk = null;

    // The image-id select's "only one image" choice. Written as an escape so
    // this file stays plain ASCII: a literal NUL byte makes grep and diff
    // treat the whole source as binary. A leading NUL cannot occur in a real
    // obs column name, so the option can never collide with one -- and the
    // value is client-only regardless, translated into the payload's
    // `single_image` flag rather than sent as it stands.
    const SINGLE_IMAGE = "\u0000single-image";

    // The cell-id select's "number the rows" choice, on the same terms and for
    // the same reason. It used to be the wording on the blank option -- which
    // made a select nobody touched indistinguishable from one deliberately
    // left on the row number, and is how a project kept a positional cell id
    // while its mask carried the label values from an obs column. Translated
    // into the payload's `row_number_ids` flag, never sent as it stands.
    const ROW_NUMBER = "\u0000row-number";

    // The Z select's "the cells have no Z" choice, on the same terms: a 2-D
    // table over a z-stack (cells segmented on a projection, say) has no such
    // column, and that is an answer rather than a blank. Translated into the
    // payload's `flat_cells` flag, never sent as it stands.
    const FLAT_CELLS = "\u0000flat-cells";

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text) node.textContent = text;
        return node;
    }

    /**
     * One row of the form: its label on the left, its control on the right.
     *
     * Every field is a row rather than a label stacked over a control, because
     * the form is a short list of "which column is this?" questions and reading
     * them down a single column of labels is how it stays scannable. "Optional"
     * rides on the label for the same reason -- as its own line under the
     * control it doubled the height of every field that had it.
     */
    //: The guidance beside the log switch (here and on the project edit page).
    const LOG_HELP = "Choose the raw intensities and turn this on (preferred): the values "
        + "are log-transformed (log1p) as they are read, which spreads dim and bright cells "
        + "apart so a gate is easier to place. Gating on raw values is not recommended. "
        + "Leave it off only when the matrix you chose is already log-transformed.";

    function fieldRow(requirement) {
        const field = el("div", "requirement-field");
        const label = el("label", null, requirement.label);
        if (requirement.optional) {
            label.appendChild(el("span", "field-hint", "optional"));
        }
        field.appendChild(label);
        return field;
    }

    /** A mask path: one input, one Browse, nothing to ask about it. */
    function maskField(requirement, state) {
        const field = fieldRow(requirement);

        const row = el("div", "import-field-row");
        const input = el("input", "form-control");
        input.type = "text";
        input.placeholder = "/path/to/segmentation.ome.tif";
        row.appendChild(input);

        const button = el("button", "browse-button", "Browse…");
        button.type = "button";
        row.appendChild(button);
        field.appendChild(row);

        // "Which machine is the mask on?" -- same control the edit page and
        // the import form use, so a mask on the user's own computer can be
        // named here too. A tool asking for one is exactly the moment somebody
        // discovers their mask never left their laptop.
        let location = null;
        if (window.PlexoraDataLocation && window.PlexoraDataLocation.available()) {
            location = window.PlexoraDataLocation.attach(input, {
                kind: "segmentation",
                onChange: (value) => { state.segmentation = value; },
            });
        }
        input.addEventListener("input", () => {
            // When the box holds a path on a machine this server cannot read,
            // the value that means anything here arrives through onChange
            // above once a node has been asked for it.
            if (!location || location.isPlainPath()) {
                state.segmentation = input.value.trim();
            }
        });
        if (typeof attachBrowseButton === "function") {
            attachBrowseButton(button, input, {
                // "any": a .zarr mask is a directory, and a file-only dialog
                // left no way to point at one. A mask's own examples where
                // the File | Folder menu shows: no .svs.
                mode: "any", filter: "image", examples: "mask",
                node: () => (location ? location.browseNode() : null),
            });
        }
        return field;
    }

    /**
     * The data file, and whatever the file itself leaves open.
     *
     * Rendered by the shared control (dataSourceField.js) rather than as a
     * bare input, because a path is not always enough to read a file by: a
     * .zarr store with several tables, or a table spanning several images,
     * has to be narrowed before anything can be loaded. This used to be an
     * input and two buttons, so picking such a store posted a path the server
     * could only refuse -- with a message telling the user to choose, and
     * nothing anywhere to choose from.
     */
    function dataField(requirement, state, controls, needs) {
        const field = fieldRow(requirement);
        // The control grows a row per open question, so the label aligns to
        // the path input rather than to the middle of the stack.
        field.classList.add("requirement-field-stacked");
        const mount = el("div", "requirement-stack");
        field.appendChild(mount);
        // The path the project already has, when it has one it cannot read --
        // a .zarr store registered before anybody picked a table. Asking for
        // that path again is asking a question the user answered at import,
        // and it is the one they are least able to retype. `inspect` opens the
        // file on mount so the table select is populated when the form
        // appears, rather than only after the path is edited.
        const known = (needs && needs.data) || null;
        let fromData = false;
        controls.data = window.PlexoraDataSourceField.mount(mount, {
            datasource: window.flaskVariables?.datasource || null,
            value: known && known.src,
            table: known && known.table,
            inspect: Boolean(known && (known.unresolved || []).length),
            onChange: (value) => {
                state.data = value.data;
                state.table = value.table;
                state.subset_column = value.subset_column;
                state.subset_value = value.subset_value;
                // The field's X/Y picker, for a file that names nothing like a
                // position. Only ever its own answer: the separate coordinates
                // question is not asked while the table is unreadable.
                if (value.coordinates || fromData) state.coordinates = value.coordinates;
                fromData = Boolean(value.coordinates);
            },
        });
        // Seeded so a user who only picks a table posts the path with it. The
        // field fires no change for a value it was handed, which is right --
        // nothing changed -- but the payload still has to carry it.
        if (known && known.src) {
            state.data = known.src;
            state.table = known.table || undefined;
        }
        return field;
    }

    /**
     * A select over the columns this project answers role questions with.
     *
     * The list arrives ready-made in `roleColumns` and is used exactly as
     * given: for AnnData and SpatialData it is the source file's `obs`,
     * unfiltered, and which of those columns holds the cell id is not
     * something a name heuristic here gets to narrow down. The prefilled
     * answer is the guess; the list is everything.
     */
    function roleField(requirement, needs, state) {
        const field = fieldRow(requirement);

        const select = el("select", "form-select");
        select.append(new Option("Choose a column…", ""));

        // The answers that name no column. Each is offered as its own option
        // rather than carried by the blank, because a blank that satisfies a
        // question is indistinguishable from one the user never looked at --
        // and both of these are the answer a conventionally-shaped file needs,
        // so the blank was reached by default and read as agreement.
        //
        // "There is only one image" cannot be inferred either: deciding it
        // needs to know which column identifies the image, which is this
        // question. "Number the rows" is right only when the mask's labels run
        // in file order, which nothing here can check.
        const isImageId = requirement.role === "image_id";
        if (isImageId) {
            select.append(new Option("This data has only one image", SINGLE_IMAGE));
        }
        // Asked only on a z-stack, beside X and Y.
        const isZ = requirement.role === "z";
        if (isZ) {
            select.append(new Option("No Z column (the cells are 2-D)", FLAT_CELLS));
        }
        // Present only for the formats whose adapter can number the rows
        // itself; a CSV's cell id is always one of its own columns.
        const fallback = (needs.roleDefaults || {})[requirement.role];
        if (fallback) {
            select.append(new Option(fallback, ROW_NUMBER));
        }

        const candidates = needs.roleColumns || [];
        candidates.forEach((name) => select.append(new Option(name, name)));

        // Prefilled with whatever the project holds, which for a `confirm`
        // requirement is the predictor's guess -- the thing the user is here to
        // look at. Seeded into state too, so accepting it unchanged (no change
        // event) still posts the value rather than clearing the role.
        const current = (needs.roleAnswers || {})[requirement.role] || "";
        if (current && candidates.includes(current)) {
            select.value = current;
            state.roles[requirement.role] = current;
        } else if (isImageId && needs.singleImage) {
            select.value = SINGLE_IMAGE;
            state.single_image = true;
        } else if (isZ && needs.flatCells) {
            select.value = FLAT_CELLS;
            state.flat_cells = true;
        } else if (fallback && needs.rowNumberIds) {
            select.value = ROW_NUMBER;
            state.row_number_ids = true;
        }
        select.addEventListener("change", () => {
            if (isImageId) {
                // Mutually exclusive: each write clears the other, so the
                // payload never claims one image AND names a column.
                state.single_image = select.value === SINGLE_IMAGE;
                state.roles[requirement.role] =
                    select.value === SINGLE_IMAGE ? null : (select.value || null);
                return;
            }
            if (isZ) {
                state.flat_cells = select.value === FLAT_CELLS;
                state.roles[requirement.role] =
                    select.value === FLAT_CELLS ? null : (select.value || null);
                return;
            }
            if (fallback) {
                // Same pairing for the cell id.
                state.row_number_ids = select.value === ROW_NUMBER;
                state.roles[requirement.role] =
                    select.value === ROW_NUMBER ? null : (select.value || null);
                return;
            }
            state.roles[requirement.role] = select.value || null;
        });

        field.appendChild(select);
        return field;
    }

    /**
     * Where each cell's position is read from.
     *
     * One question, not the two column roles it used to be -- see
     * coordinateField.js for why, and for the shape of the answer. Rendered by
     * the shared control so this surface and the project edit page cannot
     * disagree about what they are asking or what they post back.
     */
    function coordinatesField(requirement, needs, state) {
        const field = fieldRow(requirement);
        field.classList.add("requirement-field-stacked");
        const mount = el("div", "requirement-stack");
        field.appendChild(mount);
        // Seeded up front, like every other field here: accepting a prefilled
        // value fires no change event, and without this a confirmed-unchanged
        // answer would post nothing and be asked again on the next open.
        const control = window.PlexoraCoordinateField.mount(mount, {
            ...(needs.coordinateOptions || {}),
            name: `coordinates-${requirement.key}`,
            onChange: (value) => { state.coordinates = value; },
        });
        state.coordinates = control.value();
        return field;
    }

    /**
     * Which matrix the marker values are read from, and whether to log them.
     *
     * Two controls on one row because they are one decision: "what numbers am
     * I thresholding". A file commonly holds raw counts in `X` and a
     * log-transformed copy in a layer, and nothing about the numbers themselves
     * says which is which -- so a threshold set on the wrong one is not a
     * cosmetic mistake, it is a meaningless number. The log switch covers the
     * other half: a file with only raw counts has no layer to pick, and the
     * values still need transforming before a threshold on them reads sensibly.
     *
     * The select is dropped when the file carries only `X` -- one option is not
     * a choice -- but the switch stays, because it is still a real question.
     */
    function featuresField(requirement, needs, state) {
        const field = fieldRow(requirement);
        const row = el("div", "requirement-inline");

        const options = needs.featureOptions || [];
        // Seeded into state up front: accepting what is shown fires no change
        // event, and the answer still has to reach the server.
        // A file with a log-transformed layer opens on it, with the log switch
        // off (`features.suggested_layer`).
        state.features_layer = needs.featureSuggested || needs.featureSource || "X";
        // Which file the numbers come from and what they look like as stored,
        // under the row: the switch asks "already logged?", and that cannot
        // be answered by somebody shown neither. Follows the select.
        const values = valuesLine(needs.featureValues || {});
        if (options.length > 1) {
            const select = el("select", "form-select");
            options.forEach((option) => select.append(new Option(option.label, option.value)));
            select.value = state.features_layer;
            select.addEventListener("change", () => {
                state.features_layer = select.value;
                values.show(select.value);
            });
            row.appendChild(select);
        }
        values.show(state.features_layer);

        const toggle = el("label", "requirement-inline-check");
        const box = el("input");
        box.type = "checkbox";
        box.checked = Boolean(needs.featureLog) && !needs.featureSuggested;
        state.features_log = box.checked;
        box.addEventListener("change", () => {
            state.features_log = box.checked;
        });
        toggle.append(box, el("span", null, "Apply log normalisation"));
        row.appendChild(toggle);
        row.appendChild(logHelp());

        field.appendChild(row);
        field.appendChild(values.node);
        return field;
    }

    /**
     * "<file> . <matrix>" in a chip, then one line on the stored values
     * (`features.stored_values` words it server-side), for whichever matrix is
     * shown. Hidden when the server described none -- an older server, or a
     * matrix it could not read and so cannot name.
     */
    function valuesLine(described) {
        const node = el("div", "requirement-values field-hint");
        const chip = el("span", "requirement-values-source");
        const says = el("span", "requirement-values-says");
        node.append(chip, says);
        function show(matrix) {
            const info = described[matrix] || null;
            node.hidden = !(info && (info.source || info.says));
            if (node.hidden) return;
            chip.textContent = info.source || "";
            chip.title = info.source || "";
            chip.hidden = !info.source;
            says.textContent = info.says || "";
            says.hidden = !info.says;
        }
        return { node, show };
    }

    /**
     * What the log switch is for, behind a "?" beside it. The switch alone
     * ("log1p") said nothing to someone who does not already know that a
     * threshold is hard to place on raw intensities, which span orders of
     * magnitude with the dim cells crushed against zero.
     */
    function logHelp() {
        const help = el("button", "requirement-help");
        help.type = "button";
        help.setAttribute("aria-label", LOG_HELP);
        help.setAttribute("data-tooltip", LOG_HELP);
        const glyph = el("span", "fas fa-circle-question");
        glyph.setAttribute("aria-hidden", "true");
        help.appendChild(glyph);
        return help;
    }

    /**
     * The marker/metadata split -- and only that.
     *
     * The classifier can also carry the role selects (the edit page uses it
     * that way), but not here: this form already renders a field per role the
     * plugin asked for, so handing it labels drew every one of them a second
     * time inside the metadata box. It also drew the ones nothing asked for --
     * a CSV import showed a "Cell type column" select that no installed plugin
     * reads and the user had no reason to answer.
     */
    function classificationField(requirement, needs, state) {
        const field = el("div", "requirement-field requirement-field-wide");
        field.appendChild(el("label", null, requirement.label));
        const mount = el("div");
        field.appendChild(mount);

        const classifier = PlexoraColumnClassifier.mount(mount, {
            markers: (needs.columns || {}).markers || [],
            metadata: (needs.columns || {}).metadata || [],
            roleLabels: {},
            onChange: () => {
                const value = classifier.value();
                state.columns = { markers: value.markers, metadata: value.metadata };
                Object.assign(state.roles, value.roles);
            },
        });
        // Seed immediately: a user who accepts the prediction unchanged never
        // fires onChange, and the form would otherwise post nothing.
        const initial = classifier.value();
        state.columns = { markers: initial.markers, metadata: initial.metadata };
        Object.assign(state.roles, initial.roles);
        return field;
    }

    /**
     * Draw the form, and hand back the controls the save step has to consult.
     *
     * Only the data field is in there: it is the one control whose answer is
     * not complete the moment it is typed (see dataSourceField.js), so saving
     * has to ask it whether it is ready. Kept out of `state`, which is posted
     * as it stands.
     */
    /**
     * A layer this tool needs, which is not a path to type but data to import.
     *
     * So the row is a state line and a button, not a file field: what it wants
     * is a Xenium run or a boundary file, and the import dialog already knows
     * how to take one scoped to this sample. The three states it can be in --
     * absent, still preparing, failed -- come off the requirement's label,
     * which the server words (see `plugin.layer_requirement`), because how a
     * question is put is core's and what is needed is the plugin's.
     */
    function layerField(requirement, state, datasource) {
        const field = fieldRow(requirement);
        const row = el("div", "import-field-row");
        const button = el("button", "browse-button", "Add layer…");
        button.type = "button";
        button.addEventListener("click", () => {
            window.PlexoraImportSample?.open({
                sample: datasource,
                // What kind of data this tool is asking for, so the dialog's
                // invitation names it rather than saying "a file or folder".
                modality: requirement.key.replace(/^layer:/, ""),
            });
        });
        row.appendChild(button);
        field.appendChild(row);
        return field;
    }

    function render(dialog, needs, state, datasource) {
        const controls = {};
        const body = dialog.querySelector(".requirements-body");
        body.replaceChildren();

        // Missing first, then the prefilled ones, then what is merely offered:
        // the empty fields are what block the tool, so they lead.
        const all = [...(needs.missing || []), ...(needs.confirm || []),
                     ...(needs.optional || [])];
        // Every key rendered is a key the user has now been asked about, blank
        // answer included -- that is what stops an optional field they chose to
        // skip from reappearing on every open.
        state.confirm = all.map((requirement) => requirement.key);

        all.forEach((requirement) => {
            if (requirement.kind === "data") {
                body.appendChild(dataField(requirement, state, controls, needs));
            } else if (requirement.kind === "segmentation") {
                body.appendChild(maskField(requirement, state));
            } else if (requirement.kind === "role") {
                body.appendChild(roleField(requirement, needs, state));
            } else if (requirement.kind === "coordinates") {
                body.appendChild(coordinatesField(requirement, needs, state));
            } else if (requirement.kind === "features") {
                body.appendChild(featuresField(requirement, needs, state));
            } else if (requirement.kind === "classification") {
                body.appendChild(classificationField(requirement, needs, state));
            } else if (requirement.kind === "layer") {
                body.appendChild(layerField(requirement, state, datasource));
            }
        });

        const blocking = (needs.missing || []).length;
        // "Before this tool can open" is a lie when there is no tool -- core
        // asks on its own behalf for the Cells control's Add Data button, and
        // for anything else that needs a fact the project has not got.
        dialog.querySelector(".requirements-title").textContent = needs.tool
            ? (blocking ? "Before this tool can open" : `Set up ${needs.label}`)
            : "Additional information required";
        // Three cases, not two. Blocking is core's to word. A prefilled form is
        // core's too -- "we guessed, check it" is true of every plugin. A form
        // made entirely of things nobody has to fill in is the one core cannot
        // word: the generic line claims Plexora filled them in from the data,
        // and for a plugin whose fields are all optional nothing was filled in
        // and nothing is required, so the sentence is false twice over. That
        // one comes from the plugin (Plugin.intro).
        const optionalOnly = !blocking && !(needs.confirm || []).length;
        dialog.querySelector(".requirements-subtitle").textContent = !needs.tool
            ? "Plexora needs a little more information about this project to continue."
            : blocking
            ? `${needs.label} needs a little more about this project.`
            : (optionalOnly && needs.intro)
                ? needs.intro
                : `Check what ${needs.label} will use. Plexora filled these in from the data — you will not be asked again.`;

        // On a form where nothing is required, closing is the wrong answer for
        // somebody who wants the tool without filling anything in: the caller
        // re-enters only on a true result, so a plugin that requires nothing
        // would stay unopenable, and declining has to be RECORDED, not just
        // obeyed. Skip goes through the same save as Continue, with whatever
        // the user did not fill in left blank -- which is what marks the offer
        // answered and stops it coming back on every open. Anywhere else the
        // X in the corner is the way out, and there is no Cancel beside it.
        dialog.querySelector('[data-action="skip"]').hidden = !optionalOnly;

        return controls;
    }

    function buildDialog() {
        const dialog = document.createElement("dialog");
        dialog.className = "requirements-modal";
        dialog.innerHTML = `
            <form method="dialog" class="requirements-form">
                <div class="requirements-head">
                    <div class="requirements-heading">
                        <h2 class="requirements-title">Before this tool can open</h2>
                        <p class="requirements-subtitle"></p>
                    </div>
                    <button type="button" class="plx-picker-close requirements-close"
                            data-action="close" title="Close" aria-label="Close">
                        <span class="fas fa-xmark" aria-hidden="true"></span>
                    </button>
                </div>
                <div class="requirements-body"></div>
                <div class="requirements-error" role="alert" hidden></div>
                <div class="requirements-actions">
                    <button type="button" class="btn btn-secondary" data-action="skip" hidden>Skip</button>
                    <button type="button" class="btn btn-primary" data-action="save">Continue</button>
                </div>
            </form>
        `;
        document.body.appendChild(dialog);
        return dialog;
    }

    /**
     * Ask for everything `needs` reports missing; resolve true once the tool
     * can open.
     *
     * @param datasource the project name
     * @param needs      the payload from tool_routes' `_needs()`
     * @returns Promise<boolean> — false if the user cancelled
     */
    function collect(datasource, needs) {
        // Two askers, one form. Opening Thresholding and an agent session
        // waiting on the same set-up (agentPanel's `needs_setup`) can both
        // ask at once: the second shares the form that is up, and both hear
        // how it ended. Replacing it left the first asker's promise unsettled
        // -- the tool never opened -- and showed the user the form twice.
        if (openAsk && openAsk.datasource === datasource && openDialog === openAsk.dialog) {
            return openAsk.promise;
        }
        if (openAsk) openAsk.close(false);
        else if (openDialog) openDialog.remove();
        const dialog = openDialog = buildDialog();
        const error = dialog.querySelector(".requirements-error");
        const save = dialog.querySelector('[data-action="save"]');
        let state = { roles: {} };
        let controls = render(dialog, needs, state, datasource);
        dialog.showModal();
        // A first-time user is walked through this form (services/tutorials.js, core.tool-setup).
        window.dispatchEvent(new CustomEvent("plexora:requirements-shown", { detail: { tool: needs.tool || null, datasource } }));

        const asker = { datasource, dialog, promise: null, close: null };
        asker.promise = new Promise((resolve) => {
            function close(result) {
                dialog.close();
                dialog.remove();
                window.dispatchEvent(new CustomEvent("plexora:requirements-closed", { detail: { saved: Boolean(result) } }));
                if (openDialog === dialog) openDialog = null;
                if (openAsk === asker) openAsk = null;
                resolve(result);
            }
            asker.close = close;

            const closer = dialog.querySelector('[data-action="close"]');
            const skip = dialog.querySelector('[data-action="skip"]');
            // "Skip" on an all-optional form is an empty Continue: it saves
            // nothing but the list of keys the form showed, which is what
            // records the offer as declined. See render().
            skip.addEventListener("click", () => submit());
            // The X and Escape are a plain way out, on every form. They leave
            // the offer standing for next time, which is the right reading of
            // a close that might not have been a decision -- and it is safe
            // because a false result means the caller does not re-enter.
            closer.addEventListener("click", () => close(false));
            dialog.addEventListener("cancel", () => close(false));

            save.addEventListener("click", () => submit());

            async function submit() {
                save.disabled = true;
                skip.disabled = true;
                closer.disabled = true;
                error.hidden = true;
                // A data file the user has not finished describing -- a store
                // whose table is still unpicked -- is not something to post.
                // The server would reject it with a message asking for a
                // choice, which reads as nonsense when the control offering
                // that choice is on screen and untouched.
                // Wait for a reading that is merely still running, rather
                // than refusing the click for being early. Only a question the
                // user has to answer -- an unpicked table, an unchosen image --
                // stops the save below.
                await controls.data?.settled?.();
                const waiting = controls.data?.blocking?.();
                if (waiting) {
                    error.textContent = waiting;
                    error.hidden = false;
                    save.disabled = false;
                    skip.disabled = false;
                    closer.disabled = false;
                    return;
                }
                const task = window.PlexoraStatus?.begin("Saving");
                try {
                    // `keys` when no tool asked: the reply has to report what
                    // is STILL outstanding, and without a plugin to consult the
                    // only thing that says what this form was about is the form
                    // itself. Sent alongside `tool` rather than instead of it,
                    // so one shape covers both askers.
                    const payload = { tool: needs.tool, keys: needs.keys, ...state };
                    const send = async () => {
                        const response = await fetch(
                            plexoraUrl(`${encodeURIComponent(datasource)}/requirements`),
                            {
                                method: "POST",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify(payload),
                            },
                        );
                        return response;
                    };
                    // Naming a data file makes this save read that file, which
                    // on a multi-image table is the longest thing this dialog
                    // ever does. Show the stages over the form rather than a
                    // disabled button and nothing else -- and offer to stop
                    // watching: the save runs on, the navbar chip follows it,
                    // and the page takes the cells on when they land.
                    const body = dialog.querySelector(".requirements-body");
                    let backgrounded = false;
                    const work = payload.data ? send() : null;
                    const response = work && window.PlexoraTableProgress
                        ? await window.PlexoraTableProgress.watch({
                            datasource, work, mount: body,
                            title: "Preparing this project’s cells",
                            onBackground: () => {
                                backgrounded = true;
                                task?.done();
                                window.PlexoraLoadProgress?.follow?.(datasource, work.then(
                                    async (reply) => {
                                        const said = await reply.clone().json().catch(() => ({}));
                                        return Boolean(reply.ok && said.success);
                                    }, () => false));
                                // "Not now" to whatever asked: the tool opens
                                // when somebody opens it again, with its cells.
                                close(false);
                            },
                        })
                        : await (work || send());
                    if (backgrounded) return;
                    const result = await response.json();
                    if (!response.ok || !result.success) {
                        throw new Error(result.error || "Could not save");
                    }
                    task?.done();

                    // An answer that changed what gets read means the page is
                    // holding the previous table's statistics, and the tool
                    // about to open is drawn from them. Re-fetch before handing
                    // back, so the caller never renders a panel of the numbers
                    // the user just stopped reading.
                    if (result.reloaded) {
                        await window.__plexora?.refreshDataset?.();
                    }

                    // Both lists, because they are different questions and the
                    // second one only becomes askable once the first is
                    // answered: naming a data file is what makes "which column
                    // is the cell id" a question with answers, and for a plugin
                    // that merely OFFERS that column it arrives as optional
                    // rather than missing. Closing on `stillMissing` alone shut
                    // the form the instant the file was attached, one question
                    // short of the point.
                    if (!(result.stillMissing || []).length
                        && !(result.stillOptional || []).length) {
                        return close(true);
                    }
                    // Answering one question can reveal others -- naming the
                    // data file is what makes "which column is the cell id"
                    // answerable. Re-ask rather than guessing what is next.
                    needs = await fetchNeeds(datasource, needs.tool, needs.keys);
                    if (!needs) return close(true);
                    state = { roles: {} };
                    controls = render(dialog, needs, state, datasource);
                    // Say why the form came back. Leaving a blocking select on
                    // "Choose a column…" lands here, and re-rendering the same
                    // fields with nothing said reads as the button doing
                    // nothing at all.
                    const open = (needs.missing || []).map((r) => r.label);
                    if (open.length) {
                        error.textContent = `Still needed: ${open.join(", ")}.`;
                        error.hidden = false;
                    }
                    save.disabled = false;
                    skip.disabled = false;
                    closer.disabled = false;
                } catch (e) {
                    task?.fail("Save failed");
                    error.textContent = e.message;
                    error.hidden = false;
                    save.disabled = false;
                    skip.disabled = false;
                    closer.disabled = false;
                }
            }
        });
        openAsk = asker;
        return asker.promise;
    }

    /**
     * The outstanding requirements, or null when there is nothing to ask.
     *
     * Two routes, one shape. A named tool asks what IT stops for; core asks
     * what the project does not know, about the keys it names. The payloads
     * are built by the same function server-side, so everything below this
     * line is unaware of which one answered.
     */
    async function fetchNeeds(datasource, tool, keys) {
        const url = tool
            ? `${encodeURIComponent(datasource)}/tools/${encodeURIComponent(tool)}/requirements`
            : `${encodeURIComponent(datasource)}/requirements`
              + (keys && keys.length
                  ? `?keys=${encodeURIComponent(keys.join(","))}` : "");
        const response = await fetch(plexoraUrl(url));
        const payload = await response.json();
        if (!payload.success) return null;
        // `optional` counts. It is the only list a plugin that requires nothing
        // ever fills, so leaving it out made "outstanding" mean "blocking" and
        // handed back null the moment a data file was attached -- closing the
        // form on the pass that was about to ask which column holds the cell id.
        const outstanding = (payload.missing || []).length
            + (payload.confirm || []).length
            + (payload.optional || []).length;
        return outstanding ? payload : null;
    }

    /**
     * Ask for named requirements mid-session, after a tool is already open.
     *
     * Gating uses this: an image-id column only matters when the user chooses
     * to write gates back to the source file, long after the panel opened.
     * Resolves true once the named keys are satisfied.
     */
    async function require(datasource, tool, keys) {
        // `keys` asks a different question from the ordinary lists: not "what
        // has the user not been asked yet" but "what does this action need
        // right now". An optional field they were offered and skipped is
        // absent from the first and present in the second, which is the whole
        // reason this takes the explicit route rather than filtering `optional`.
        const url = `${encodeURIComponent(datasource)}/tools/${encodeURIComponent(tool)}`
            + `/requirements?keys=${encodeURIComponent(keys.join(","))}`;
        const full = await fetch(plexoraUrl(url)).then((r) => r.json());
        if (!full.success) return false;

        const wanted = full.requested || [];
        if (!wanted.length) return true;
        // Shown as required here even for an optional input: the caller cannot
        // do what the user just asked for without it.
        return collect(datasource, {
            ...full,
            missing: wanted.map((r) => ({ ...r, optional: false })),
            confirm: [],
            optional: [],
        });
    }

    /**
     * Ask for named facts about a project, with no plugin in the question.
     *
     * The Cells control's "Add Seg Mask" / "Add Data" button is what this is
     * for. Nothing declared a requirement -- the user pressed a control that
     * cannot work without a mask -- and the alternative was sending them to the
     * edit page, which rebuilds the whole viewer to answer one question.
     *
     * Resolves true when nothing was missing or everything asked for was
     * given, false when the user backed out.
     */
    async function ask(datasource, keys) {
        const needs = await fetchNeeds(datasource, null, keys);
        if (!needs) return true;
        return collect(datasource, needs);
    }

    return { collect, require, ask };
})();

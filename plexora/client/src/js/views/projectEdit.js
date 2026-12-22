/**
 * projectEdit.js -- editing an existing project.
 *
 * The page is generated from the project record, not from a fixed form: a
 * section renders only when `project.has` says it applies. A project with just
 * an image shows an image summary and two empty slots, not a wall of
 * coordinate pickers it has no columns for; an AnnData project shows its read
 * spec and never the CSV column classifier.
 *
 * The image is deliberately the one thing that cannot change — everything a
 * project derives (channel names, the tile pyramid, the mask's geometry) is
 * keyed to it, so swapping it is a new project rather than an edit.
 *
 * Saving posts only what changed. The server merges, so a field this page
 * never renders can never be cleared by saving.
 */
(function () {
    /**
     * The "Where the data lives" section.
     *
     * Every project gets it, including the ordinary one whose three resources
     * are all on this machine -- because once somewhere else is possible at
     * all, "this is here" is a fact worth stating rather than an absence to be
     * inferred.
     *
     * A resource is offered to a node only when that node is actually serving
     * something of the right kind right now. Listing every registered node and
     * letting the user find out afterwards would turn a two-second answer into
     * a failed attach, and the failure would arrive wearing the costume of a
     * broken project.
     */
    function wireResources(projectName) {
        const section = document.getElementById("edit_resources_section");
        const mount = document.getElementById("edit_resources");
        const error = document.getElementById("edit_resources_error");
        if (!section || !mount) return;

        const url = plexoraUrl(`project/${encodeURIComponent(projectName)}/resources`);

        function fail(message) {
            error.textContent = message;
            error.hidden = false;
        }

        function render(payload) {
            error.hidden = true;
            mount.textContent = "";
            const nodes = payload.nodes || [];
            (payload.resources || []).forEach((resource) => {
                if (!resource.present) return;
                mount.appendChild(row(resource, nodes));
            });
            section.hidden = false;
        }

        // JSON rather than a delimited pair: a node name and a resource id are
        // both free text, and any separator picked here is a separator somebody
        // eventually puts in a name.
        function bindingValue(node, id) {
            return JSON.stringify({ node: node, id: id });
        }

        function row(resource, nodes) {
            const line = document.createElement("div");
            line.className = "import-field resource-row";

            const label = document.createElement("div");
            label.className = "resource-row-label";
            label.textContent = resource.label;
            line.appendChild(label);

            const select = document.createElement("select");
            select.className = "form-select";

            const here = document.createElement("option");
            here.value = "";
            here.textContent = "This machine";
            select.appendChild(here);

            let matched = false;
            nodes.forEach((node) => {
                (node.resources || [])
                    .filter((offered) => offered.kind === resource.kind)
                    .forEach((offered) => {
                        const option = document.createElement("option");
                        option.value = bindingValue(node.name, offered.id);
                        option.textContent = node.name + " — " + offered.id;
                        if (resource.node === node.name
                            && resource.resourceId === offered.id) {
                            option.selected = true;
                            matched = true;
                        }
                        select.appendChild(option);
                    });
            });

            // A binding whose node is asleep, or is no longer serving that id,
            // still has to be visible and still has to be what the control
            // shows -- otherwise the page would quietly report the resource as
            // local, and the next change would make that true.
            if (resource.provider === "node" && !matched) {
                const stale = document.createElement("option");
                stale.value = bindingValue(resource.node, resource.resourceId);
                stale.textContent = resource.node + " — " + resource.resourceId
                    + " (not answering)";
                stale.selected = true;
                select.appendChild(stale);
            } else if (resource.provider !== "node") {
                here.selected = true;
            }

            line.appendChild(select);

            const where = document.createElement("span");
            where.className = "field-hint resource-row-where";
            where.textContent = resource.provider === "node"
                ? "Served by node “" + resource.node + "”."
                : (resource.path || "On this machine.");
            line.appendChild(where);

            // Bringing a resource home needs an answer this page does not have:
            // one that was on a node has no local copy by construction, so
            // "this machine" is a question ("where?") rather than an
            // instruction. The row asks it inline instead of failing.
            const homecoming = document.createElement("div");
            homecoming.className = "resource-row-home";
            homecoming.hidden = true;
            const pathInput = document.createElement("input");
            pathInput.type = "text";
            pathInput.className = "form-control";
            pathInput.placeholder = "Path to the file on this machine";
            const apply = document.createElement("button");
            apply.type = "button";
            apply.className = "btn btn-outline-light";
            apply.textContent = "Use this file";
            homecoming.appendChild(pathInput);
            homecoming.appendChild(apply);
            line.appendChild(homecoming);

            function send(body) {
                select.disabled = true;
                apply.disabled = true;
                return fetch(plexoraUrl(
                        `project/${encodeURIComponent(projectName)}/resources/${resource.kind}`),
                      {
                          method: "POST",
                          headers: { "Content-Type": "application/json" },
                          body: JSON.stringify(body),
                      })
                    .then((response) => response.json())
                    .then((answer) => {
                        if (answer.error) fail(answer.error);
                        return load();
                    })
                    .catch((exception) => fail(String(
                        (exception && exception.message)
                        || "Could not change where this resource is read from.")))
                    .finally(() => {
                        select.disabled = false;
                        apply.disabled = false;
                    });
            }

            select.addEventListener("change", () => {
                const chosen = select.value ? JSON.parse(select.value) : null;
                if (!chosen && resource.provider === "node") {
                    error.hidden = true;
                    homecoming.hidden = false;
                    pathInput.focus();
                    return;
                }
                homecoming.hidden = true;
                send(chosen
                    ? { node: chosen.node, resource_id: chosen.id }
                    : { node: "", resource_id: "" });
            });

            apply.addEventListener("click", () => send({ path: pathInput.value }));
            pathInput.addEventListener("keydown", (event) => {
                if (event.key === "Enter") send({ path: pathInput.value });
            });
            return line;
        }

        function load() {
            return fetch(url)
                .then((response) => response.json())
                .then((payload) => {
                    if (payload.error) return fail(payload.error);
                    render(payload);
                })
                .catch(() => {
                    // A section that cannot be drawn is hidden rather than left
                    // half-rendered: nothing else on this page depends on it,
                    // and an empty control that looks live is worse than none.
                    section.hidden = true;
                });
        }

        load();
    }

    PlexoraPage.register(() => {
        const root = document.getElementById("project-edit");
        if (!root) return;

        const project = JSON.parse(root.dataset.project);
        const needs = root.dataset.needs ? JSON.parse(root.dataset.needs) : null;
        const state = { roles: {}, columns: null };
        let classifier = null;
        let coordinates = null;

        // Mirrors requirementsModal.js's option value for "only one image" --
        // both surfaces translate it into the payload's `single_image` flag
        // and neither ever sends it as it stands.
        const SINGLE_IMAGE = "\u0000single-image";
        // And the cell id's "number the rows" choice -- see requirementsModal.js
        // for why it is an option rather than the wording on the blank.
        const ROW_NUMBER = "\u0000row-number";

        // The Layers section. Two verbs and no more: importing one opens the
        // same dialog every other surface opens, scoped to this sample, and
        // removing one is a DELETE of the registration -- never of the file,
        // which is the user's and which Plexora only ever read.
        document.getElementById("layer_add_edit")?.addEventListener("click", () => {
            window.PlexoraImportSample?.open({
                sample: project.name,
                onClose: () => window.location.reload(),
            });
        });
        root.querySelectorAll(".config-layer-remove").forEach((button) => {
            button.addEventListener("click", async () => {
                const id = button.dataset.layer;
                const sure = await window.PlexoraConfirm.ask({
                    title: `Remove ${id}?`,
                    body: "The layer stops being drawn. The file it was read "
                        + "from is left exactly where it is.",
                    confirm: "Remove",
                    danger: true,
                });
                if (!sure) return;
                await fetch(
                    plexoraUrl(`project/${encodeURIComponent(project.name)}/layers/`
                               + encodeURIComponent(id)),
                    {method: "DELETE"});
                window.location.reload();
            });
        });

        // The third verb: a pencil per row, for correcting what the importer
        // recognised a file as. The reference image's editor is its image
        // type, which re-reads the file through the same POST the Save button
        // sends; every other layer's is a PATCH of its name and modality.
        // Applied at once, like Remove -- a correction that waited for a Save
        // further down the page would read as having done nothing.
        root.querySelectorAll(".config-layer-edit").forEach((button) => {
            const row = button.closest(".config-layer");
            const editor = row?.querySelector(".config-layer-editor");
            if (!editor) return;
            const fields = () => [...editor.querySelectorAll(
                "[data-field], #edit_image_type, #edit_z_semantics, #edit_t_semantics")];
            const reset = () => fields().forEach((field) => {
                field.value = field.dataset.stored ?? "";
            });
            const toggle = (open) => {
                editor.hidden = !open;
                button.setAttribute("aria-expanded", String(open));
                if (open) fields()[0]?.focus();
                else reset();
            };
            button.addEventListener("click", () => toggle(editor.hidden));
            editor.querySelector(".config-layer-cancel")
                ?.addEventListener("click", () => toggle(false));
            editor.querySelector(".config-layer-apply")?.addEventListener("click", async (event) => {
                const apply = event.currentTarget;
                const id = button.dataset.layer;
                const base = `project/${encodeURIComponent(project.name)}`;
                let request;
                const imageType = editor.querySelector("#edit_image_type");
                if (imageType) {
                    // The reference image's two readings: its type, and how a
                    // stack's Z axis is read. Sent together, applied together.
                    const zSemantics = editor.querySelector("#edit_z_semantics");
                    const tSemantics = editor.querySelector("#edit_t_semantics");
                    const body = {};
                    if (imageType.value !== (imageType.dataset.stored || "")) {
                        body.imageType = imageType.value;
                    }
                    if (zSemantics && zSemantics.value !== (zSemantics.dataset.stored || "")) {
                        body.zSemantics = zSemantics.value;
                    }
                    if (tSemantics && tSemantics.value !== (tSemantics.dataset.stored || "")) {
                        body.tSemantics = tSemantics.value;
                    }
                    if (!Object.keys(body).length) {
                        toggle(false);
                        return;
                    }
                    request = [base, "POST", body];
                } else {
                    const body = {};
                    editor.querySelectorAll("[data-field]").forEach((field) => {
                        if (field.value !== (field.dataset.stored ?? "")) {
                            body[field.dataset.field] = field.value;
                        }
                    });
                    if (!Object.keys(body).length) {
                        toggle(false);
                        return;
                    }
                    request = [`${base}/layers/${encodeURIComponent(id)}`, "PATCH", body];
                }
                apply.disabled = true;
                try {
                    const response = await fetch(plexoraUrl(request[0]), {
                        method: request[1],
                        headers: {"Content-Type": "application/json"},
                        body: JSON.stringify(request[2]),
                    });
                    const result = await response.json().catch(() => ({}));
                    if (!response.ok || result.success === false) {
                        throw new Error(result.error || "Could not change the layer");
                    }
                    window.location.reload();
                } catch (failure) {
                    apply.disabled = false;
                    let message = editor.querySelector(".config-layer-error");
                    if (!message) {
                        message = document.createElement("span");
                        message.className = "field-hint config-layer-error";
                        message.setAttribute("role", "alert");
                        editor.querySelector(".config-layer-actions")?.before(message);
                    }
                    message.textContent = failure.message;
                }
            });
        });

        const maskInput = document.getElementById("edit_segmentation");
        // "Which machine is the mask on?" -- rendered only when there is a
        // second machine to mean anything by it. A mask can move between them
        // freely, unlike the image: nothing derived from the project is in the
        // mask's coordinates, so repointing it costs nothing but a reload.
        let maskLocation = null;
        if (maskInput) {
            if (window.PlexoraDataLocation && PlexoraDataLocation.available()) {
                maskLocation = PlexoraDataLocation.attach(maskInput,
                                                          { kind: "segmentation" });
            }
            // Nothing else on this page wires a Browse button: the upload
            // page's script is what attaches [data-browse-target], and it does
            // not load here -- so both buttons sat there doing nothing.
            // By the row, not the input's parent: the machine chip puts the
            // input in a box of its own.
            const maskBrowse = maskInput.closest(".import-field-row")
                .querySelector(".browse-button");
            if (typeof attachBrowseButton === "function") {
                attachBrowseButton(maskBrowse, maskInput, {
                    // "any": a .zarr mask is a directory, and a file-only
                    // dialog left no way to point at one. A mask's own
                    // examples where the File | Folder menu shows: no .svs.
                    mode: "any", filter: "image", examples: "mask",
                    node: () => (maskLocation ? maskLocation.browseNode() : null),
                });
            }
        }

        // -- Data file ------------------------------------------------------
        // The shared control (dataSourceField.js), not a bare input: a .zarr
        // store with several tables, or a table spanning several images, needs
        // narrowing before it can be read at all, and swapping one in here used
        // to post a path the server could only refuse.
        const dataMount = document.getElementById("edit_data_field");
        const dataField = dataMount && window.PlexoraDataSourceField.mount(dataMount, {
            id: "edit_data",
            datasource: project.name || null,
            value: project.data?.src || "",
            // The table already chosen inside a store, and -- when nothing has
            // been chosen -- an inspection on mount so the picker is on screen
            // when the page is. Ordinarily this field opens nothing for a
            // stored path, because a project that already reads its file has
            // an answer for every question about it. A project whose table is
            // still undecided is exactly the one where the stored path IS the
            // open question.
            table: project.data?.table || null,
            inspect: Boolean((project.data?.unresolved || []).length),
            hint: dataMount.dataset.hint,
        });

        // -- Column classifier (CSV only) ---------------------------------
        const classifierMount = document.getElementById("edit_classifier");
        if (classifierMount && project.has.columns) {
            classifier = PlexoraColumnClassifier.mount(classifierMount, {
                markers: project.columns.markers,
                metadata: project.columns.metadata,
                roles: project.roles,
                roleLabels: project.roleLabels,
                onChange: () => {
                    const value = classifier.value();
                    state.columns = { markers: value.markers, metadata: value.metadata };
                    Object.assign(state.roles, value.roles);
                },
            });
        }

        // -- Role selects (AnnData / SpatialData) --------------------------
        // The classifier already owns roles for CSV, so these render only for
        // the formats whose columns are not user-classified. Options, current
        // answer and blank-option wording all come from the server, which is
        // what keeps this identical to the requirements modal -- for these
        // formats the question is about the file's own obs columns and the
        // answer goes into the read spec, and neither surface knows that.
        const rolesMount = document.getElementById("edit_roles");
        if (rolesMount && !project.has.columns && project.has.data) {
            const candidates = project.roleColumns || [];

            function configField(labelText) {
                const field = document.createElement("div");
                field.className = "config-field";
                const label = document.createElement("label");
                label.textContent = labelText;
                field.appendChild(label);
                rolesMount.appendChild(field);
                return field;
            }

            // x/y are not column roles for these formats -- an obsm array holds
            // both axes, so they are one question with its own control. Shared
            // with the requirements modal (coordinateField.js) so the two
            // surfaces ask and post the same thing.
            const coordinateOptions = project.coordinateOptions;
            const asksCoordinates = !!coordinateOptions
                && Object.keys(coordinateOptions).length > 0;
            const roles = (project.editableRoles || []).filter(
                (role) => !(asksCoordinates && (role === "x" || role === "y")));

            roles.forEach((role) => {
                const field = configField(project.roleLabels[role]);
                const select = document.createElement("select");
                select.className = "form-select";
                select.append(new Option("—", ""));
                if (role === "image_id") {
                    // The other answer, and the only true one for data with no
                    // such column. See the same option in requirementsModal.js.
                    select.append(new Option("This data has only one image",
                                             SINGLE_IMAGE, false, project.singleImage));
                }
                // Likewise for the cell id: an option, not the wording on the
                // blank, so choosing it is something the user did.
                const fallback = (project.roleDefaults || {})[role];
                if (fallback) {
                    select.append(new Option(fallback, ROW_NUMBER, false,
                                             project.rowNumberIds));
                }
                const current = (project.roleAnswers || {})[role];
                candidates.forEach((name) => {
                    select.append(new Option(name, name, false, current === name));
                });
                select.addEventListener("change", () => {
                    if (role === "image_id") {
                        state.single_image = select.value === SINGLE_IMAGE;
                        state.roles[role] =
                            select.value === SINGLE_IMAGE ? null : (select.value || null);
                        return;
                    }
                    if (fallback) {
                        state.row_number_ids = select.value === ROW_NUMBER;
                        state.roles[role] =
                            select.value === ROW_NUMBER ? null : (select.value || null);
                        return;
                    }
                    state.roles[role] = select.value || null;
                });
                field.appendChild(select);
            });

            if (asksCoordinates) {
                const field = configField("Cell coordinates");
                coordinates = window.PlexoraCoordinateField.mount(field, {
                    ...coordinateOptions,
                    name: "edit-coordinates",
                    onChange: (value) => { state.coordinates = value; },
                });
            }
        }

        // -- Cell layer ----------------------------------------------------
        const cellLayerInput = document.getElementById("edit_cell_layer");

        // -- Image type ----------------------------------------------------
        const imageTypeInput = document.getElementById("edit_image_type");

        // -- Expression matrix ---------------------------------------------
        const featuresInput = document.getElementById("edit_features_layer");
        const featuresLogInput = document.getElementById("edit_features_log");

        // -- Highlight what a tool is waiting for --------------------------
        // Reached from the Tools menu without JavaScript: the same requirement
        // list the modal would have rendered, pointed at the fields that
        // answer it. `confirm` counts as well as `missing` -- a tool opened for
        // the first time on a well-named table has nothing missing and still
        // wants its guesses looked at.
        const outstanding = [...(needs?.missing || []), ...(needs?.confirm || [])];
        if (needs && outstanding.length) {
            const banner = document.getElementById("edit_needs");
            banner.hidden = false;
            banner.textContent = needs.missing.length
                ? `${needs.label} needs: ${needs.missing.map((r) => r.label).join(", ")}.`
                : `Check what ${needs.label} will use, then save.`;
            const first = outstanding[0];
            const target = first.kind === "segmentation" ? maskInput
                : first.kind === "data" ? dataMount
                    : first.kind === "features" ? (featuresInput || featuresLogInput)
                        : classifierMount || rolesMount;
            target?.scrollIntoView({ block: "center", behavior: "smooth" });
            target?.classList.add("field-wanted");
        }

        // -- Where the data lives -------------------------------------------
        //
        // Applied immediately, not on Save. Attaching a resource re-reads it,
        // which is a different size of thing from changing a role, and one
        // button that meant both would be a button nobody could predict.
        wireResources(project.name);

        // -- Save ----------------------------------------------------------
        const save = document.getElementById("edit_save");
        const error = document.getElementById("edit_error");

        /**
         * The requirement keys this page put in front of the user, in the
         * server's vocabulary (plexora/api/plugin.py). Derived from what was
         * rendered rather than hardcoded, so a section that does not apply to
         * this project never claims to have asked about it.
         */
        function renderedKeys() {
            const keys = [];
            if (classifierMount && project.has.columns) keys.push("markers");
            if (project.has.features) keys.push("features");
            const roleFields = classifier ? Object.keys(project.roleLabels)
                : (project.editableRoles || []);
            keys.push(...roleFields.map((role) => `role:${role}`));
            // Its own key, because for these formats it is its own question --
            // and role:x/role:y are never asked here, so confirming them would
            // claim the user was shown something the page did not render.
            if (coordinates) {
                keys.push("coordinates");
            }
            return keys;
        }

        save.addEventListener("click", async () => {
            save.disabled = true;
            error.hidden = true;

            // A data file the user has not finished describing -- a store
            // whose table is still unpicked -- is not something to post. The
            // server would refuse it by asking for a choice, which reads as
            // nonsense with the control offering that choice right there.
            // Wait for a reading that is merely still running (see
            // dataSourceField.settled) rather than refusing the click for
            // being early.
            await dataField?.settled?.();
            const waiting = maskLocation?.blocking() || dataField?.blocking();
            if (waiting) {
                error.textContent = waiting;
                error.hidden = false;
                save.disabled = false;
                return;
            }

            const task = window.PlexoraStatus?.begin("Saving project");

            const payload = {};
            // Only send a path field when its value differs from what is
            // stored. Sending it unchanged would be harmless but would make
            // the server re-read the file and rebuild the mask pyramid, which
            // is minutes of work for a no-op save.
            // What the field would submit, which for a mask on the user's own
            // computer is a node address rather than the path in the box.
            const mask = maskLocation ? maskLocation.submitValue()
                                      : maskInput?.value.trim();
            if (maskInput && mask !== (project.segmentation.src || "")) {
                payload.segmentation = mask;
            }
            // The data file carries three companions when it changes -- which
            // table inside the store, and which image inside the table. They
            // go only with a changed path, since that is the only thing they
            // describe.
            const data = dataField?.value();
            // A coordinate answer comes from the field only when the file names
            // nothing like a position, so it goes with the path even when the
            // path is the stored one: it is what makes that path readable.
            if (data && (data.data !== (project.data?.src || "") || data.coordinates)) {
                payload.data = data.data;
                if (data.table) payload.table = data.table;
                if (data.subset_column) {
                    payload.subset_column = data.subset_column;
                    payload.subset_value = data.subset_value;
                }
                if (data.coordinates) payload.coordinates = data.coordinates;
            }
            if (Object.keys(state.roles).length) payload.roles = state.roles;
            if (state.columns) payload.columns = state.columns;
            if (state.single_image !== undefined) {
                payload.single_image = state.single_image;
            }
            if (state.row_number_ids !== undefined) {
                payload.row_number_ids = state.row_number_ids;
            }
            // Same rule as the path fields above: only when it differs. The
            // control seeds itself from the stored spec at mount, so sending it
            // unconditionally would re-read the file on every no-op save.
            const chosen = state.coordinates;
            const stored = (project.coordinateOptions || {}).current || {};
            if (chosen && JSON.stringify(chosen) !== JSON.stringify(stored)) {
                payload.coordinates = chosen;
            }
            // The same rule as every other field here, and it was the only one
            // not following it: sending the select's value unconditionally
            // turned a default into an override on every save, including saves
            // that were about something else entirely. "" is a real value to
            // send -- it clears an override -- so this compares rather than
            // testing for truth.
            if (cellLayerInput
                && cellLayerInput.value !== (cellLayerInput.dataset.stored || "")) {
                payload.cellLayer = cellLayerInput.value;
            }
            // Same rule, and here it earns its keep twice over: the server
            // re-reads the whole image for this one, so sending it on a save
            // that was about something else would rebuild the project's channel
            // list to say exactly what it already said.
            if (imageTypeInput
                && imageTypeInput.value !== (imageTypeInput.dataset.stored || "")) {
                payload.imageType = imageTypeInput.value;
            }
            // Sent only when they differ: the server re-reads the file for
            // either, and saving an unchanged form should stay free.
            if (featuresInput && featuresInput.value !== project.featureSource) {
                payload.features_layer = featuresInput.value;
            }
            if (featuresLogInput && featuresLogInput.checked !== Boolean(project.featureLog)) {
                payload.features_log = featuresLogInput.checked;
            }
            // The display name, when it changed. The server trims it and folds
            // its whitespace; "" clears it back to the project's name.
            const titleInput = document.getElementById("edit_title");
            if (titleInput) {
                const wanted = titleInput.value.trim().split(/\s+/).join(" ");
                if (wanted !== (project.title || "")) payload.title = wanted;
            }
            // Saving is the user looking at these values and accepting them,
            // which is the same act the requirements modal asks for -- so a
            // tool opened afterwards must not ask about them again. Sent as the
            // keys this page rendered, whether or not their value changed.
            payload.confirm = renderedKeys();

            try {
                const send = () => fetch(
                    plexoraUrl(`project/${encodeURIComponent(project.name)}`),
                    {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify(payload),
                    },
                );
                // Only when the data file itself is being changed: that is what
                // makes this save re-read the table, and on a multi-image file
                // it is the longest thing this page does. Every other save is
                // fast enough that a panel would only flash.
                const response = payload.data && window.PlexoraTableProgress
                    ? await window.PlexoraTableProgress.watch({
                        datasource: project.name, work: send(),
                        title: "Preparing this project’s cells",
                    })
                    : await send();
                // Read as text first, as importSample.js's readJson does: a
                // page that is not JSON -- a proxy's, or a server error page --
                // otherwise reaches the user as the parser's complaint about
                // it, `Unexpected token '<', "<!doctype "...`.
                const text = await response.text();
                let result;
                try {
                    result = JSON.parse(text);
                } catch (parseError) {
                    result = {error: `Plexora's server failed (HTTP ${response.status}) `
                        + "and did not say why. The terminal Plexora is running in "
                        + "has the details."};
                }
                if (!response.ok || !result.success) {
                    throw new Error(result.error || "Could not save the project");
                }
                task?.done();

                // Deliberately NOT PlexoraRouter.go: a save is the one thing
                // that makes a live viewer wrong. It can attach a mask,
                // repoint the data file or change which matrix is read, and
                // the running viewer is holding the config, the column
                // statistics and a loaded datasource from before all of it.
                // "The project actually changed" is exactly the case the
                // router refuses to paper over, so this asks for the reload
                // it needs rather than routing back to a stale one.
                //
                // A pending mask conversion no longer changes this. It used to
                // put a blocking overlay over THIS form and hold the user here
                // until the job finished -- minutes, on a real slide, spent
                // looking at a form, for work running on the server that needed
                // nothing from the browser. The viewer opens now and shows the
                // job itself (views/segmentationWait.js), over the image the
                // user came here to add a mask to.
                window.location.href = plexoraUrl(encodeURIComponent(project.name));
            } catch (e) {
                // The old save reported failure as HTTP 200 with no message and
                // the client navigated away regardless. Say what went wrong and
                // stay put.
                task?.fail("Save failed");
                error.textContent = e.message;
                error.hidden = false;
                save.disabled = false;
            }
        });
    });
})();

/* The pixel-size control, `alwaysShow`, unlike the viewer's: this page is
   where a physical size the FILE states is meant to be correctable. No viewer
   to tell -- the scale bar is on the other page, and it re-reads the endpoint
   when it loads. Here rather than inline in project_edit.html: the website's
   Content-Security-Policy runs no inline script. A page controller, so a
   routed visit starts it too (no DOMContentLoaded, the script not run again),
   and named from the page's own project: a routed page keeps the viewer's
   flaskVariables, which carry no `datasetName`. */
PlexoraPage.register(() => {
    const root = document.getElementById("project-edit");
    if (!root || typeof ScaleCalibration !== "function") return;
    let name = null;
    try {
        name = JSON.parse(root.dataset.project || "{}").name || null;
    } catch (error) {
        name = null;
    }
    name = name || (window.flaskVariables && window.flaskVariables.datasetName);
    if (!name) return;
    new ScaleCalibration(name, null, { alwaysShow: true }).init();
});

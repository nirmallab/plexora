/**
 * dataSourceField.js -- "which data file?", asked the same way everywhere.
 *
 * A path alone does not name a table. A .zarr store can hold several, and a
 * table can span several images, and neither is answerable from the file --
 * the server refuses to import until one is picked (see import_routes'
 * replace_project_data). The upload page has asked both questions since it was
 * written; the requirements modal and the edit page asked neither, so choosing
 * a multi-table store on either one posted a path the server could only
 * reject, with the message "choose which one to load" and nothing to choose
 * from.
 *
 * So the question lives here, once, and all three surfaces mount it: path
 * input, its picker, and the table/image selects that appear only when the
 * file itself forces the choice. What it produces is exactly the keys the
 * server reads -- `data`, `table`, `subset_column`, `subset_value`, and
 * `coordinates` when the file names nothing like a cell position.
 *
 * Two properties worth keeping:
 *
 * - **Nothing is inspected until the path changes.** The edit page mounts this
 *   with the project's stored file, already imported and already answered;
 *   re-opening it on load would re-read a multi-gigabyte store to ask a
 *   question that has an answer. The exception is `inspect: true`, which a
 *   caller passes for a source that is recorded but UNREADABLE -- a store
 *   whose table nobody picked. There the stored path is precisely the question
 *   that has no answer, so the file is opened on mount and the picker is on
 *   screen when the form appears rather than after the user retypes a path
 *   they already gave.
 * - **It reports what it is still waiting for.** `blocking()` is the caller's
 *   way to refuse to save rather than post something the server will reject --
 *   and to say why, in the same words the picker beside it is asking.
 */
window.PlexoraDataSourceField = (function () {
    const DATA_TYPE_LABELS = {
        csv: "CSV table",
        parquet: "Parquet table",
        anndata: "AnnData",
        spatialdata: "SpatialData store",
    };

    const DEFAULT_HINT =
        "CSV, Parquet, AnnData (.h5ad) or SpatialData (.zarr).";

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text) node.textContent = text;
        return node;
    }

    /**
     * @param container where to render
     * @param options   `value` the path already stored (never inspected unless
     *   `inspect`), `table` the table already chosen inside it, `inspect` to
     *   open that stored path on mount because it cannot be read as it stands,
     *   `id` for the input when a caller needs to address it, `hint` the
     *   resting note under the field, and `onChange` called with value()
     *   whenever any of the four keys changes.
     * @returns { value(), blocking(), settled(), element, input, location }
     */
    function mount(container, options = {}) {
        const initial = (options.value || "").trim();
        const onChange = options.onChange || function () {};

        const root = el("div", "data-source-field");
        const row = el("div", "import-field-row");
        const input = el("input", "form-control");
        input.type = "text";
        input.placeholder = options.placeholder || "/path/to/cells.csv";
        input.value = initial;
        if (options.id) input.id = options.id;
        row.appendChild(input);

        // Declared before it is built, because the browse buttons below close
        // over it and are wired first. `attach` no longer emits on mount --
        // that hazard is gone at the source -- but the ordering still stands.
        let location = null;

        // A .zarr store is a directory and a .csv/.h5ad is a file, and one
        // input takes both -- so one button takes both, in mode "any". There
        // used to be two, File… and Store…, which asked the user to classify
        // their own file before they were allowed to point at it.
        const browse = el("button", "browse-button", "Browse…");
        browse.type = "button";
        if (typeof attachBrowseButton === "function") {
            attachBrowseButton(browse, input, {
                mode: "any", filter: "data",
                // Asked at click time: the Local/Remote switch below can be
                // flipped long after this button was wired.
                node: () => (location ? location.browseNode() : null),
            });
        }
        row.appendChild(browse);
        root.appendChild(row);

        // "Which machine is this file on?" -- on every launch, because there is
        // always somewhere else it could be. Attached after `row` is in `root`,
        // because it mounts itself into the row and its status line into the
        // field around it.
        if (window.PlexoraDataLocation && window.PlexoraDataLocation.available()) {
            location = window.PlexoraDataLocation.attach(input, {
                kind: options.kind || "table",
                onChange: () => schedule(),
            });
        }

        const note = el("span", "field-hint", options.hint || DEFAULT_HINT);
        root.appendChild(note);

        const tableField = el("div", "data-source-extra");
        const tableSelect = el("select", "form-select");
        tableField.append(tableSelect,
            el("span", "field-hint",
               "This store holds several tables. Choose which one holds the cells."));
        tableField.hidden = true;
        root.appendChild(tableField);

        const subsetField = el("div", "data-source-extra");
        const subsetSelect = el("select", "form-select");
        const subsetHint = el("span", "field-hint");
        subsetField.append(subsetSelect, subsetHint);
        subsetField.hidden = true;
        root.appendChild(subsetField);

        // Where each cell is, asked only when the file names nothing like a
        // position (no obsm['spatial'], no obs X_centroid/x/...). The server
        // detects every ordinary name itself; this is for the rest.
        const coordField = el("div", "data-source-extra");
        const coordRow = el("div", "import-field-row");
        const xSelect = el("select", "form-select");
        const ySelect = el("select", "form-select");
        xSelect.setAttribute("aria-label", "X coordinate");
        ySelect.setAttribute("aria-label", "Y coordinate");
        coordRow.append(xSelect, ySelect);
        coordField.append(coordRow, el("span", "field-hint",
            "No cell positions found. Choose the X and Y columns."));
        coordField.hidden = true;
        root.appendChild(coordField);

        container.appendChild(root);

        const state = {
            table: null,
            subsetColumn: null,
            subsetValue: null,
            blocking: null,
            coordinates: null,
            coordBlocking: null,
        };

        // Replies can arrive out of order when someone types quickly, and a
        // stale one would re-show a picker for a file no longer in the box.
        let token = 0;
        let timer = null;
        let pending = false;
        //: The inspection currently in flight, so Save can WAIT for it instead
        //: of refusing. Resolved (never rejected) when the reply lands.
        let inFlight = null;

        /** The path or node address this field would submit. */
        function submitted() {
            return location ? location.submitValue() : input.value.trim();
        }

        function value() {
            return {
                data: submitted(),
                table: state.table || undefined,
                subset_column: state.subsetColumn || undefined,
                subset_value: state.subsetValue || undefined,
                coordinates: state.coordinates || undefined,
            };
        }

        /**
         * What still stops this being saved, or null.
         *
         * Only questions the USER has to answer. A reading that is merely still
         * running is not one of those -- see `settled()`, which is what callers
         * await first.
         */
        function blocking() {
            // The file has to have reached the other machine before anything
            // can be read from it, so this comes first.
            const held = location && location.blocking();
            if (held) return held;
            return state.blocking || state.coordBlocking;
        }

        /**
         * Resolves once nothing is being read any more.
         *
         * Save used to consult `blocking()` as a snapshot and refuse with
         * "Still reading the data file — try again in a moment." That is a
         * refusal for being early, on a field that shows no sign of working:
         * a large .h5ad takes seconds to inspect, nothing on screen says so,
         * and pressing the button was the only way to find out. Waiting is
         * what the user meant by pressing Save.
         */
        async function settled() {
            while (inFlight) {
                const current = inFlight;
                await current;
                // A keystroke during the await starts another; keep waiting
                // until the box has actually stopped changing.
                if (inFlight === current) break;
            }
        }

        function emit() {
            onChange(value());
        }

        function reset() {
            state.table = null;
            state.subsetColumn = null;
            state.subsetValue = null;
            state.blocking = null;
            state.coordinates = null;
            state.coordBlocking = null;
            tableField.hidden = true;
            subsetField.hidden = true;
            coordField.hidden = true;
        }

        function schedule() {
            clearTimeout(timer);
            const path = submitted();
            // The stored file is already imported and already answered. Only a
            // change is a question, which is also what keeps a mount free.
            if (path === initial) {
                reset();
                input.classList.remove("is-valid", "is-invalid");
                note.textContent = options.hint || DEFAULT_HINT;
                emit();
                return;
            }
            reset();
            emit();
            if (!path) {
                input.classList.remove("is-valid", "is-invalid");
                note.textContent = options.hint || DEFAULT_HINT;
                return;
            }
            // Every inspection opens the file, and an .h5ad is not cheap to
            // open -- so wait for a pause in typing rather than per keystroke.
            timer = setTimeout(() => inspect(null), 250);
        }

        /**
         * @param table which table inside a .zarr store to look at, on the
         *   second pass. Everything below the table picker is a question about
         *   a table, so a multi-table store cannot answer any of it until one
         *   is named.
         */
        async function inspect(table) {
            const mine = ++token;
            const path = submitted();
            if (!path) return;
            pending = true;
            // Say so. An .h5ad spanning sixty images takes real time to
            // inspect, and until this line the field looked idle throughout.
            note.textContent = "Reading the data file…";
            let done;
            inFlight = new Promise((resolve) => { done = resolve; });
            const finish = () => {
                if (mine === token) { pending = false; inFlight = null; }
                done();
            };

            let payload;
            try {
                const response = await fetch(plexoraUrl("inspect_data"), {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    // The project this field belongs to, when there is
                    // one: its image's name is what preselects the image
                    // inside a table that spans several.
                    body: JSON.stringify({ path, table: table || null,
                                           datasource: options.datasource || null }),
                });
                payload = await response.json();
            } catch (e) {
                finish();
                note.textContent = options.hint || DEFAULT_HINT;
                return;  // transport failures are reported by PlexoraStatus
            }
            if (mine !== token) { done(); return; }  // a newer path is in the box
            finish();

            if (!payload.ok) {
                input.classList.remove("is-valid");
                input.classList.add("is-invalid");
                note.textContent = payload.error || "Unreadable";
                state.blocking = payload.error || "That data file cannot be read.";
                emit();
                return;
            }

            input.classList.remove("is-invalid");
            input.classList.add("is-valid");
            note.textContent = DATA_TYPE_LABELS[payload.data_type] || payload.data_type;
            state.blocking = null;

            if (!table && (payload.tables || []).length > 1) {
                // Choosing re-runs this with the table, which is what puts the
                // image question -- a store with several tables has no answer
                // to it until one is named.
                showTables(payload.tables);
                emit();
                return;
            }
            state.table = table || payload.table || null;
            if ((payload.ambiguous || []).length) {
                showSubset(payload.ambiguous[0]);
            }
            // `coordinates` is {} only when the server looked and found
            // nothing; absent (an older server, a data node) asks nothing.
            const found = payload.coordinates;
            if (found && !Object.keys(found).length
                    && ((payload.obs_columns || []).length || (payload.obsm || []).length)) {
                showCoordinates(payload.obs_columns || [], payload.obsm || []);
            } else {
                coordField.hidden = true;
                state.coordinates = null;
                state.coordBlocking = null;
            }
            emit();
        }

        function showCoordinates(columns, arrays) {
            const COORD_WAIT = "Choose which columns hold each cell's X and Y.";
            xSelect.replaceChildren(new Option("X…", ""));
            ySelect.replaceChildren(new Option("Y…", ""));
            columns.forEach((name) => {
                xSelect.append(new Option(name, `obs:${name}`));
                ySelect.append(new Option(name, name));
            });
            // An obsm array holds both axes at once, so choosing one answers Y.
            arrays.forEach((entry) => {
                xSelect.append(new Option(`${entry.name} (obsm, X and Y)`,
                                          `obsm:${entry.name}`));
            });
            const update = () => {
                const picked = xSelect.value;
                const isArray = picked.startsWith("obsm:");
                ySelect.disabled = isArray;
                if (isArray) {
                    state.coordinates = { source: "obsm", obsm_key: picked.slice(5) };
                } else if (picked && ySelect.value) {
                    state.coordinates = { source: "obs", x_column: picked.slice(4),
                                          y_column: ySelect.value };
                } else {
                    state.coordinates = null;
                }
                state.coordBlocking = state.coordinates ? null : COORD_WAIT;
                emit();
            };
            xSelect.onchange = update;
            ySelect.onchange = update;
            ySelect.disabled = false;
            coordField.hidden = false;
            state.coordinates = null;
            state.coordBlocking = COORD_WAIT;
        }

        function showTables(tables) {
            tableSelect.replaceChildren();
            tableSelect.append(new Option("Choose a table…", ""));
            tables.forEach((table) => {
                tableSelect.append(new Option(
                    `${table.name} — ${table.n_obs} cells × ${table.n_var} markers`,
                    table.name,
                ));
            });
            // Assigned rather than added: this runs again on every
            // re-inspection, and addEventListener would stack a handler each
            // time.
            tableSelect.onchange = () => {
                subsetField.hidden = true;
                state.subsetColumn = null;
                state.subsetValue = null;
                state.table = tableSelect.value || null;
                state.blocking = tableSelect.value
                    ? null : "Choose which table in the store holds the cells.";
                emit();
                if (tableSelect.value) inspect(tableSelect.value);
            };
            tableField.hidden = false;
            state.table = null;
            state.blocking = "Choose which table in the store holds the cells.";
        }

        function showSubset(ambiguous) {
            // The server's match for this project's image, by name. Chosen,
            // and said to be chosen: a name is evidence, not proof.
            const suggested = (ambiguous.values || []).includes(ambiguous.suggested)
                ? ambiguous.suggested : null;
            subsetHint.textContent = suggested
                ? `This table covers several images (column "${ambiguous.column}"). `
                  + `${suggested} matches this project's image by name — change it `
                  + "if that is wrong."
                : `This table covers several images (column "${ambiguous.column}"). `
                  + "Choose the one this project's image shows.";
            subsetSelect.replaceChildren();
            subsetSelect.append(new Option("Choose an image…", ""));
            (ambiguous.values || []).forEach(
                (item) => subsetSelect.append(new Option(item, item)));
            subsetSelect.onchange = () => {
                state.subsetValue = subsetSelect.value || null;
                state.blocking = subsetSelect.value
                    ? null : "Choose which image in the table this project shows.";
                emit();
            };
            subsetField.hidden = false;
            state.subsetColumn = ambiguous.column;
            subsetSelect.value = suggested || "";
            state.subsetValue = suggested;
            state.blocking = suggested
                ? null : "Choose which image in the table this project shows.";
        }

        input.addEventListener("input", schedule);
        // browsePicker dispatches both; `input` alone would miss nothing, but
        // the upload page's fields listen on keyup and this stays in step.
        input.addEventListener("keyup", schedule);

        // A stored path that cannot be read as it stands. The user gave it and
        // it is right; what is missing is the choice inside it, so the file is
        // opened now and the picker is there when the form is. `options.table`
        // rides along so a store whose table WAS chosen but whose image was not
        // asks the second question rather than the first again.
        if (options.inspect && initial) {
            state.table = options.table || null;
            inspect(options.table || null);
        } else if (options.table) {
            state.table = options.table;
        }

        return { value, blocking, settled, element: root, input, location };
    }

    return { mount };
})();

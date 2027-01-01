// SCIMAP's requests, and the small DOM helpers every view file shares.
//
// One error shape for the whole page: a refusal from the server arrives as
// `ScimapApi.Refusal` carrying the server's code, its sentence and its detail,
// so a step can show "Over the Starter limit" with the numbers rather than a
// status line.
window.ScimapApi = (function () {
    "use strict";

    class Refusal extends Error {
        constructor(status, body) {
            super((body && (body.message || body.error)) || ("HTTP " + status));
            this.status = status;
            this.code = (body && body.error) || "error";
            this.detail = (body && body.detail) || {};
            // The refusal's heading and its one way forward
            // (`{label, kind, target}`), drawn by scimapError.js.
            this.title = (body && body.title) || "";
            this.action = (body && body.action) || null;
            this.body = body || {};
        }
    }

    let base = "";
    //: While the page draws a remembered view (scimapWorkspace.js ViewCache),
    //: writes wait for the server's own answer: `hold(promise)`.
    let held = null;

    function hold(promise) {
        const settled = Promise.resolve(promise).then(() => null, () => null);
        held = settled;
        settled.then(() => { if (held === settled) held = null; });
    }

    // A request the page waits on that takes more than BUSY_AFTER ms shows a
    // thin moving bar under the top bar, so a slow read never looks like a
    // stall. Background polls (QUIET) never show it.
    const BUSY_AFTER = 400;
    const QUIET = /^\/api\/(stamp|status|licence|overlay)\b|\/pieces\/early\b|\/noticed\b/;
    let pending = 0;
    let busyTimer = 0;
    let busyNode = null;

    function busy(on) {
        pending = Math.max(0, pending + (on ? 1 : -1));
        if (pending && !busyTimer && !(busyNode && busyNode.isConnected)) {
            busyTimer = setTimeout(() => {
                busyTimer = 0;
                if (!pending) return;
                const root = document.querySelector(".sm-workspace");
                if (!root) return;
                const header = root.querySelector(".sm-header");
                busyNode = document.createElement("div");
                busyNode.className = "sm-busy";
                busyNode.setAttribute("role", "progressbar");
                busyNode.setAttribute("aria-label", "Working");
                busyNode.style.top = header ? (header.offsetTop + header.offsetHeight) + "px" : "0px";
                root.append(busyNode);
            }, BUSY_AFTER);
        }
        if (!pending) {
            clearTimeout(busyTimer);
            busyTimer = 0;
            if (busyNode) { busyNode.remove(); busyNode = null; }
        }
    }

    function setBase(url) {
        base = String(url || "").replace(/\/$/, "");
    }

    function url(path) {
        return base + path;
    }

    // The data view sends a table whose header equals an earlier one's as `same_as` (server/data.py compact):
    // its lists are filled back in here, so every caller sees whole rows.
    const HEADER_LISTS = ["marker_names", "columns", "metadata"];
    function withRows(promise) {
        return promise.then((answer) => {
            const rows = answer && answer.data && answer.data.rows;
            if (Array.isArray(rows)) {
                rows.forEach((row) => {
                    const same = row.same_as != null ? rows[row.same_as] : null;
                    if (!same) return;
                    HEADER_LISTS.forEach((k) => {
                        if (row[k] !== undefined) return;
                        const d = (row.delta || {})[k];
                        if (!d) { row[k] = same[k]; return; }
                        const gone = new Set(d.drop);
                        const list = same[k].filter((x) => !gone.has(x));
                        d.add.forEach(([i, x]) => list.splice(i, 0, x));
                        row[k] = list;
                    });
                    delete row.delta;
                });
            }
            return answer;
        });
    }

    async function request(method, path, body, options) {
        if (held && method !== "GET") await held;
        const init = { method, headers: {} };
        if (body instanceof FormData) {
            init.body = body;
        } else if (body !== undefined) {
            init.headers["Content-Type"] = "application/json";
            init.body = JSON.stringify(body);
        }
        if (options && options.signal) init.signal = options.signal;
        const loud = !(options && options.quiet) && !QUIET.test(path);
        if (loud) busy(true);
        let response;
        let payload = null;
        try {
            response = await fetch(url(path), init);
            try {
                payload = await response.json();
            } catch (err) {
                payload = null;
            }
        } finally {
            if (loud) busy(false);
        }
        if (!response.ok || (payload && payload.success === false)) {
            throw new Refusal(response.status, payload);
        }
        return payload || {};
    }

    /** A binary answer (ArrayBuffer); a refusal still comes as JSON. */
    async function binary(path) {
        const response = await fetch(url(path));
        if (!response.ok) {
            let payload = null;
            try { payload = await response.json(); } catch (err) { payload = null; }
            throw new Refusal(response.status, payload);
        }
        return response.arrayBuffer();
    }

    const nb = (id) => "/api/notebooks/" + encodeURIComponent(id);
    const cell = (id, cid) => nb(id) + "/cells/" + encodeURIComponent(cid);

    let told = "";

    /** What only the page knows of a visit (server/usage.py): it was left, it came back, a sheet was opened or
     *  worked in. Nothing waits for it, and the same word twice in a row is said once. `left` goes by beacon,
     *  since the page is going. */
    function usage(id, event) {
        try {
            if (!id || told === id + " " + event) return;
            told = id + " " + event;
            const body = JSON.stringify({ event });
            if (event === "left" && navigator.sendBeacon &&
                navigator.sendBeacon(url(nb(id) + "/usage"), new Blob([body], { type: "application/json" }))) return;
            fetch(url(nb(id) + "/usage"), { method: "POST", headers: { "Content-Type": "application/json" }, body, keepalive: true })
                .catch(() => null);
        } catch (err) { /* counting never breaks the page */ }
    }

    return {
        Refusal,
        setBase,
        hold,
        url,
        usage,
        // The answer is kept: `ScimapApi.needs` says which features wait for a
        // newer SCIMAP Pro, for views that have no status of their own.
        status: () => request("GET", "/api/status").then((a) => {
            if (a && a.status) window.ScimapApi.needs = a.status.needs || {};
            return a;
        }),
        tools: () => request("GET", "/api/tools"),
        places: () => request("GET", "/api/places"),
        warm: () => request("POST", "/api/warm", {}),
        notebooks: (kind, ref) => request("GET", "/api/notebooks" +
            (kind ? "?kind=" + encodeURIComponent(kind) + "&ref=" + encodeURIComponent(ref) : "")),
        create: (kind, ref, title) => request("POST", "/api/notebooks", { kind, ref, title }),
        // Owner D1: copy or share data another notebook already works on.
        chooseData: (id, data) => request("POST", nb(id) + "/data_choice", { data }),
        ownCopy: (id) => request("POST", nb(id) + "/own_copy", {}),
        // `check`: the page opened or came back into focus; the server looks
        // for writes made to the working file outside Plexora first.
        // `options.guideCatalog`: the guide catalogue comes with it (the boot's).
        view: (id, check, options) => {
            const query = [check ? "check=1" : "", options && options.guideCatalog ? "guide_catalog=1" : ""].filter(Boolean);
            return request("GET", nb(id) + (query.length ? "?" + query.join("&") : ""));
        },
        patch: (id, ops, revision) => request("PATCH", nb(id), { ops, revision }),
        // `{data, also}`: also the data files no notebook left uses, and other notebooks on the same data.
        // Deleted: the notes this tab holds for it (the way back from gating or drawing in the viewer) go
        // too, so a project imported again under the same name is not met by this notebook's card.
        remove: (id, body) => request("DELETE", nb(id), body || {}).then((answer) => {
            const ids = [id].concat(((body || {}).also || []).map(String));
            ["plexora:scimap-gating", "plexora:scimap-draw"].forEach((key) => {
                try {
                    const note = JSON.parse(window.sessionStorage.getItem(key) || "null");
                    if (note && ids.includes(note.notebook_id)) window.sessionStorage.removeItem(key);
                } catch (err) { /* the viewer drops it when it asks */ }
            });
            return answer;
        }),
        deletePlan: (id) => request("GET", nb(id) + "/delete_plan"),
        duplicate: (id) => request("POST", nb(id) + "/duplicate", {}),
        plan: (id, folder) => request("GET", nb(id) + "/plan" + (folder ? "?folder=" + encodeURIComponent(folder) : "")),
        // `unverified`: "Re-run the notebook" also runs what an older Plexora made.
        runAll: (id, unverified, outdated) => request("POST", nb(id) + "/run_all", Object.assign({}, unverified ? { unverified: true } : null,
            outdated ? { outdated: true } : null)),
        run: (id, cid, body) => request("POST", cell(id, cid) + "/run", body || {}),
        cancel: (id, cid) => request("POST", cell(id, cid) + "/cancel", {}),
        result: (id, cid, refresh) => request("GET", cell(id, cid) + "/result" + (refresh ? "?refresh=1" : "")),
        // An interaction or distance step's per-image grids, as a CSV download (server: routes.cell_grids_csv).
        gridsCsvUrl: (id, cid) => url(cell(id, cid) + "/grids.csv"),
        // A file saved in the notebook (server: handson.save_file).
        fileUrl: (id, name) => url(nb(id) + "/files/" + encodeURIComponent(name)),
        colors: (id, cid, column) => request("GET", cell(id, cid) + "/colors?column=" + encodeURIComponent(column)),
        setColor: (id, column, category, color) => request("POST", nb(id) + "/colors", { column, category, color }),
        stability: (id, cid, compute) => request(compute ? "POST" : "GET", cell(id, cid) + "/stability", compute ? {} : undefined),
        // What does not fit in the gates and cell types the steps rest on (server: secondlook.py).
        noticed: (id) => request("GET", nb(id) + "/noticed"),
        // Check quality's QC review (server: qcreview.py).
        review: (id, cid) => request("GET", cell(id, cid) + "/review"),
        qualityPlan: (id, cid) => request("GET", cell(id, cid) + "/quality_plan"),
        reviewDistribution: (id, cid, finding, image) => request("GET", cell(id, cid) + "/review/distribution?finding="
            + encodeURIComponent(finding) + (image ? "&image=" + encodeURIComponent(image) : "")),
        reviewMapUrl: (id, cid, finding, image, size, runId, through) => url(cell(id, cid) + "/review/map.png?finding="
            + encodeURIComponent(finding || "") + "&image=" + encodeURIComponent(image) + "&size=" + (size || 520)
            + "&run=" + encodeURIComponent(runId || "") + (through !== undefined && through !== null ? "&through=" + through : "")),
        reviewPoints: (id, cid, image, runId) => binary(cell(id, cid) + "/review/points.bin?image=" + encodeURIComponent(image)
            + "&run=" + encodeURIComponent(runId || "")),
        reviewFlags: (id, cid, finding, image, runId, through) => binary(cell(id, cid) + "/review/flags.bin?finding="
            + encodeURIComponent(finding || "") + "&image=" + encodeURIComponent(image) + "&run=" + encodeURIComponent(runId || "")
            + (through !== undefined && through !== null ? "&through=" + through : "")),
        reviewValues: (id, cid, finding, image, runId) => binary(cell(id, cid) + "/review/values.bin?finding="
            + encodeURIComponent(finding || "") + "&image=" + encodeURIComponent(image) + "&run=" + encodeURIComponent(runId || "")),
        reviewByType: (id, cid, decisions, suggested) => request("POST", cell(id, cid) + "/review/by_type", { decisions, suggested: !!suggested }),
        reviewExamples: (id, cid, body) => request("POST", cell(id, cid) + "/review/examples", body),
        reviewView: (id, cid, finding, image) => request("POST", cell(id, cid) + "/review/view", { finding, image: image || null }),
        tissueFrame: (id, image, cid, dataId) => request("GET", nb(id) + "/tissue/frame?image=" + encodeURIComponent(image)
            + (cid ? "&cell=" + encodeURIComponent(cid) : "")
            + (dataId && dataId !== "main" ? "&data=" + encodeURIComponent(dataId) : ""), undefined, { quiet: true }),
        tissueTileUrl: (id, frame, level, x, y, channel) => url(nb(id) + "/tissue/tile/" + encodeURIComponent(frame.project)
            + "/" + level + "/" + x + "_" + y + ".webp?ch=" + encodeURIComponent(channel) + "&c=" + encodeURIComponent(frame.version)),
        tissueLabelUrl: (id, frame, level, x, y) => url(nb(id) + "/tissue/labels/" + encodeURIComponent(frame.project)
            + "/" + level + "/" + x + "_" + y + ".png?c=" + encodeURIComponent(frame.version)),
        reviewCutoff: (id, cid, body) => request("POST", cell(id, cid) + "/review/cutoff", body),
        reviewApply: (id, cid, body) => request("POST", cell(id, cid) + "/review/apply", body),
        // The Tissue pieces page (server: pieces.py): its answers applied, and one image's pieces drawn.
        figures: (id, cid) => request("GET", cell(id, cid) + "/figures"),
        figureUrl: (id, cid, name, fmt, view, opts) => url(cell(id, cid) + "/figures/" + encodeURIComponent(name) + "." + fmt +
            (view ? "?view=" + encodeURIComponent(view) + "&opts=" + encodeURIComponent(JSON.stringify(opts || {})) : "")),
        drawView: (id, cid, view, opts, compute) => request("POST", cell(id, cid) + "/draw", { view, opts: opts || {}, compute: Boolean(compute) }),
        lasso: (id, cid, polygon, color) => request("POST", cell(id, cid) + "/lasso", { polygon, color }),
        show: (id, cid, body) => request("POST", cell(id, cid) + "/view", body || {}),
        /** A map that is no step's (View data, ROIs, Subsets) in the image viewer. */
        showMap: (id, body) => request("POST", nb(id) + "/view", body || {}),
        column: (id, name, cell) => request("GET", nb(id) + "/column?name=" + encodeURIComponent(name)
            + (cell ? "&cell=" + encodeURIComponent(cell) : "")),
        estimate: (id) => request("GET", nb(id) + "/export/estimate"),
        exportUrl: (id, format, include) => url(nb(id) + "/export?format=" + encodeURIComponent(format) +
            "&include=" + encodeURIComponent(include || "workflow")),
        importFile: (file, kind, ref) => {
            const form = new FormData();
            form.append("file", file);
            if (kind) form.append("kind", kind);
            if (ref) form.append("ref", ref);
            return request("POST", "/api/import", form);
        },
        licence: () => request("GET", "/api/licence"),
        activate: (credential) => request("POST", "/api/licence/activate", { credential }),
        installLicence: (file) => {
            const form = new FormData();
            form.append("file", file);
            return request("POST", "/api/licence/install", form);
        },
        connect: () => request("POST", "/api/licence/connect", {}),
        connectPoll: (code) => request("POST", "/api/licence/connect/poll", { code }),
        history: (id, cid) => request("GET", cell(id, cid) + "/history"),
        compare: (id, cid, a, b) => request("GET", cell(id, cid) + "/compare?a=" + a + "&b=" + b),
        makeCurrent: (id, cid, version, confirm) => request("POST", cell(id, cid) + "/current", confirm ? { version, confirm } : { version }),
        restoreImported: (id, cid) => request("POST", cell(id, cid) + "/imported", {}),
        checkAdvanced: (id, cid, key, text, params) => request("POST", cell(id, cid) + "/advanced", { key, text, params }),
        functions: (tool, engine) => request("GET", "/api/tools/" + encodeURIComponent(tool) + "/functions" +
            (engine ? "?engine=" + encodeURIComponent(engine) : "")),
        reading: (id, memory) => request("POST", nb(id) + "/reading", memory ? { memory } : {}),
        // The "Here is your data" card (server/datacard.py): confirm, unit, adopt, unadopt.
        dataCard: (id, body) => request("POST", nb(id) + "/data-card", body || {}),
        // Prepare's Tissue pieces (server/pieces.py): `{answers?, apply?}`, and one image's map of its pieces.
        pieces: (id, body) => request("POST", nb(id) + "/pieces", body || {}),
        // Before the first Prepare: the background look for tissue pieces (server/piecesearly.py), started when
        // it has not run for the columns as they are; `start: false` only asks.
        piecesEarly: (id, start) => request("GET", nb(id) + "/pieces/early" + (start === false ? "?start=0" : "")),
        piecesUrl: (id, image, size, stamp) => url(nb(id) + "/pieces.png?image=" + encodeURIComponent(image)
            + "&size=" + (size || 360) + "&v=" + encodeURIComponent(stamp || "")),
        data: (id) => withRows(request("GET", nb(id) + "/data")),
        // Preprocess's Rename markers (server/data.py marker_rename_plan): `{text}`, `{path}` or `{mapping}`.
        markerNames: (id, body) => request("POST", nb(id) + "/marker_names", body),
        applyMarkerNames: (id, mapping) => request("POST", nb(id) + "/marker_names/apply", { mapping }),
        editData: (id, body) => withRows(request("POST", nb(id) + "/data", body)),
        projectColumns: (id, name) => request("GET", nb(id) + "/data/projects/" + encodeURIComponent(name)),
        editProject: (id, name, edits) => withRows(request("POST", nb(id) + "/data/projects/" + encodeURIComponent(name), { edits })),
        addTable: (id, path, splitBy) => withRows(request("POST", nb(id) + "/data/tables", { path, split_by: splitBy || null })),
        linkImage: (id, project, image, mask) => request("POST", nb(id) + "/data/image", { project, image, mask: mask || null }),
        newTable: (path, splitBy) => request("POST", "/api/tables", { path, split_by: splitBy || null }),
        // The start page: what a path is (one table, a folder of them, an image or run), then a project per table.
        inspectTable: (path) => request("POST", "/api/tables/inspect", { path }),
        newTables: (paths, dataset, splitBy) => request("POST", "/api/tables", { paths, dataset, split_by: splitBy || null }),
        samples: (id) => request("GET", nb(id) + "/samples"),
        saveSamples: (id, samples) => request("PUT", nb(id) + "/samples", { samples }),
        importSamples: (id, file) => {
            const form = new FormData();
            form.append("file", file);
            return request("POST", nb(id) + "/samples/import", form);
        },
        // Guided analysis: the guides that fit this notebook and its saved
        // progress (scimapGuideStore.js does the rest, on the viewer too).
        guideCatalog: (id) => request("GET", nb(id) + "/guide"),
        stamp: (id) => request("GET", "/api/stamp" + (id ? "?notebook=" + encodeURIComponent(id) : "")),
        // The notebook's data objects (the prepared data and each subset).
        checkObjects: (id) => request("GET", nb(id) + "/objects/check"),
        saveObjects: (id, items) => request("POST", nb(id) + "/objects/save", { items }),
        locateObject: (id, dataId, path) => request("POST", nb(id) + "/objects/locate", { data_id: dataId, path }),
        removeObject: (id, dataId) => request("POST", nb(id) + "/objects/remove", { data_id: dataId }),
        rebuildObject: (id, dataId) => request("POST", nb(id) + "/objects/rebuild", { data_id: dataId }),
        // Guided or Custom analysis (server/workflow.py).
        workflow: (id, ops) => request("POST", nb(id) + "/workflow", { ops }),
        settingsPoints: (id, body) => request("POST", nb(id) + "/settings/points", body || {}),
        introsSeen: (id, stages) => request("POST", nb(id) + "/intros", { stage: stages }),
        skipEffects: (id, stage) => request("GET", nb(id) + "/workflow/skip-effects?stage=" + encodeURIComponent(stage)),
        // Edit data settings (server/settings.py).
        settings: (id) => request("GET", nb(id) + "/settings"),
        previewSettings: (id, changes) => request("POST", nb(id) + "/settings/preview", { changes }),
        applySettings: (id, changes) => request("POST", nb(id) + "/settings", { changes }),
        // The registry the page and the assistant share (server/registry_routes.py).
        findTools: (words, limit) => request("GET", "/api/registry/search?q=" + encodeURIComponent(words) + "&limit=" + (limit || 6), undefined, { quiet: true }),
        otherFunctions: (id) => request("GET", "/api/registry/functions?notebook=" + encodeURIComponent(id), undefined, { quiet: true }),
        // The questions this notebook asks, and the tests declared for them (server/questions_routes.py).
        questions: (id, options) => {
            const asked = ["forms", "map", "findings", "ideas"].filter((k) => options && options[k]).map((k) => k + "=1");
            return request("GET", nb(id) + "/questions" + (asked.length ? "?" + asked.join("&") : ""), undefined, { quiet: true });
        },
        sayQuestion: (id, body) => request("POST", nb(id) + "/questions", body),
        testQuestion: (id, hypothesis) => request("POST", nb(id) + "/questions/test", { hypothesis }),
        // What to try next (server/ideas.py): {do: think | dismiss | test | started | restore | auto, idea}.
        // A hypothesis's own page, what moved in the notebook, and the study it is in (server/study_routes.py).
        why: (id, claim) => request("GET", nb(id) + "/why/" + encodeURIComponent(claim), undefined, { quiet: true }),
        decide: (id, claim, does) => request("POST", nb(id) + "/why/" + encodeURIComponent(claim), { do: does }),
        changed: (id) => request("GET", nb(id) + "/changed", undefined, { quiet: true }),
        researchPlot: (id, card) => request("GET", nb(id) + "/research/plot?card=" + encodeURIComponent(card), undefined, { quiet: true }),
        home: (id) => request("GET", nb(id) + "/home", undefined, { quiet: true }),
        sayStudy: (id, body) => request("POST", nb(id) + "/study", body),
        opportunity: (id, idea, does) => request("POST", nb(id) + "/opportunity", { idea, do: does }),
        branch: (id, title) => request("POST", nb(id) + "/branch", { title }),
        // For you (server/tasks.py): {task, do: answer {value} | cant | later | open} or {conversation, approval, decision}.
        tasks: (id) => request("GET", nb(id) + "/tasks", undefined, { quiet: true }),
        // Background jobs (server/jobs.py), and the page saying it is open: what happened while away comes back.
        jobs: (id) => request("GET", nb(id) + "/jobs", undefined, { quiet: true }),
        setJobs: (id, body) => request("PATCH", nb(id) + "/jobs", body),
        here: (id, hidden) => request("POST", nb(id) + "/here", hidden ? { hidden: true } : {}, { quiet: true }),
        back: (id) => request("POST", nb(id) + "/away", {}, { quiet: true }),
        sayTask: (id, body) => request("POST", nb(id) + "/tasks", body),
        sayIdea: (id, body) => request("POST", nb(id) + "/ideas", body),
        // What to do next (server/agenda.py): read it, {do: pin | unpin | dismiss | restore, move}, run a code move.
        agenda: (id) => request("GET", nb(id) + "/agenda", undefined, { quiet: true }),
        markMove: (id, doing, move) => request("POST", nb(id) + "/agenda", { do: doing, move }),
        actMove: (id, move) => request("POST", nb(id) + "/agenda/act", { move }),
        // What the model calls cost, by role (server/learning.py), and the lessons: {do: promote | forget, id, scope}.
        spend: (id, conversation) => request("GET", nb(id) + "/usage" + (conversation ? "?conversation=" + encodeURIComponent(conversation) : ""), undefined, { quiet: true }),
        lessons: (id) => request("GET", nb(id) + "/lessons", undefined, { quiet: true }),
        sayLesson: (id, body) => request("POST", nb(id) + "/lessons", body),
        // The message box (server/assistant_routes.py).
        assistant: {
            state: (id) => request("GET", nb(id) + "/assistant", undefined, { quiet: true }),
            configure: (id, fields) => request("PATCH", nb(id) + "/assistant", fields),
            credits: (id, refresh) => request("GET", nb(id) + "/assistant/credits" + (refresh ? "?refresh=1" : ""), undefined, { quiet: true }),
            message: (id, body) => request("POST", nb(id) + "/assistant/messages", body, { quiet: true }),
            events: (id, conversation, after, wait) => request("GET", nb(id) + "/assistant/events?conversation=" + encodeURIComponent(conversation)
                + "&after=" + (after || 0) + "&wait=" + (wait || 0), undefined, { quiet: true }),
            stop: (id, conversation) => request("POST", nb(id) + "/assistant/control", { conversation, action: "stop" }, { quiet: true }),
            approve: (id, conversation, approval, yes) => request("POST", nb(id) + "/assistant/approve",
                { conversation, approval, decision: yes ? "approve" : "deny" }, { quiet: true }),
            choose: (id, conversation) => request("POST", nb(id) + "/assistant/choose", { conversation }),
            turn: (id, conversation, turn, keep) => request("POST", nb(id) + "/assistant/turns", { conversation, turn, keep }),
            forget: (id, conversation) => request("DELETE", nb(id) + "/assistant/" + encodeURIComponent(conversation)),
            // A run (server/runs.py): what the sheet offers, its state, and {do: start | pause | resume | steer | undo | add | finish}.
            offer: (id) => request("GET", nb(id) + "/assistant/run?offer=1", undefined, { quiet: true }),
            run: (id) => request("GET", nb(id) + "/assistant/run", undefined, { quiet: true }),
            sayRun: (id, body) => request("POST", nb(id) + "/assistant/run", body),
        },
        overlay: () => request("GET", "/api/overlay"),
        clearOverlay: () => request("DELETE", "/api/overlay"),
        // What the study is (server/profile.py): {field, value, why} corrects a line, {field, clear: true} takes it
        // back; lookUp reads the free sources on one thing the card says is not known.
        sayProfile: (id, body) => request("POST", nb(id) + "/profile", body),
        lookUp: (id, index) => request("POST", nb(id) + "/profile/lookup", { index }),
    };
})();

// h("div.sm-x", {attrs}, children...): a few lines of DOM building, no
// framework. Text children are text nodes, never HTML.
window.ScimapDom = (function () {
    "use strict";

    function h(tag, attrs, ...children) {
        const [name, ...classes] = String(tag).split(".");
        const node = document.createElement(name || "div");
        if (classes.length) node.className = classes.join(" ");
        if (attrs) {
            for (const [key, value] of Object.entries(attrs)) {
                if (value === null || value === undefined || value === false) continue;
                if (key === "class") node.className = (node.className ? node.className + " " : "") + value;
                else if (key === "style" && typeof value === "object") Object.assign(node.style, value);
                else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
                else if (key === "text") node.textContent = value;
                else if (key === "html") node.innerHTML = value;
                else if (key in node && typeof value !== "string" && key !== "list") node[key] = value;
                else node.setAttribute(key, value === true ? "" : String(value));
            }
        }
        append(node, children);
        return node;
    }

    function append(node, children) {
        for (const child of children) {
            if (child === null || child === undefined || child === false) continue;
            if (Array.isArray(child)) append(node, child);
            else if (child instanceof Node) node.appendChild(child);
            else node.appendChild(document.createTextNode(String(child)));
        }
    }

    function icon(name, size) {
        return window.ScimapIcons.el(name, size);
    }

    function button(label, options) {
        const o = options || {};
        const cls = "sm-btn" + (o.kind ? " sm-btn-" + o.kind : "") + (o.class ? " " + o.class : "");
        return h("button." + cls.split(" ").join("."), {
            type: "button", onclick: o.onclick, disabled: o.disabled || null,
            title: o.title || null, "aria-label": o.aria || null,
        }, o.icon ? icon(o.icon) : null, label ? h("span", null, label) : null);
    }

    function iconButton(name, label, onclick, extra) {
        return h("button.sm-icon-btn" + (extra ? "." + extra : ""), {
            type: "button", "aria-label": label, title: label, onclick,
        }, icon(name));
    }

    const numberFormat = new Intl.NumberFormat("en-US");

    function n(value) {
        return value === null || value === undefined ? "—" : numberFormat.format(value);
    }

    function pct(value, digits) {
        if (value === null || value === undefined) return "—";
        const d = digits === undefined ? (value >= 10 ? 1 : 1) : digits;
        // A share above zero never reads 0.0% (PR-5).
        if (value > 0 && value < 0.5 * Math.pow(10, -d)) return "<" + Math.pow(10, -d).toFixed(d) + "%";
        return value.toFixed(d) + "%";
    }

    function bytes(value) {
        if (!value && value !== 0) return "";
        const units = ["B", "KB", "MB", "GB", "TB"];
        let v = value;
        let i = 0;
        while (v >= 1024 && i < units.length - 1) {
            v /= 1024;
            i += 1;
        }
        return (v >= 100 || i === 0 ? Math.round(v) : v.toFixed(v >= 10 ? 0 : 1)) + " " + units[i];
    }

    function seconds(value) {
        if (value === null || value === undefined) return "";
        if (value < 1) return "under a second";
        if (value < 60) return value.toFixed(value < 10 ? 1 : 0) + " s";
        const m = Math.floor(value / 60);
        const s = Math.round(value % 60);
        return m + " min" + (s ? " " + s + " s" : "");
    }

    function clock(value) {
        const total = Math.max(0, Math.floor(value));
        const m = Math.floor(total / 60);
        const s = total % 60;
        return m + ":" + String(s).padStart(2, "0");
    }

    function tildePath(path, home) {
        if (!path) return "";
        if (home && path.indexOf(home) === 0) return "~" + path.slice(home.length);
        // macOS's /Users/Shared is everyone's folder, not a home: it is said as it is.
        return path.replace(/^\/Users\/(?!Shared(?:\/|$))[^/]+/, "~").replace(/^\/home\/[^/]+/, "~");
    }

    // Change what a node holds and slide its height from the old size to the
    // new one: every fold and unfold on the page moves the same way. The
    // node's top never moves, so nothing jumps under the pointer.
    function reduced() {
        return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    }

    function slide(node, from, ms) {
        if (!node || !node.isConnected || reduced()) return;
        const to = node.getBoundingClientRect().height;
        if (from === null || from === undefined || Math.abs(to - from) < 2) return;
        const duration = ms || Math.min(260, 140 + Math.abs(to - from) / 12);
        node.style.height = from + "px";
        node.style.overflow = "hidden";
        void node.offsetHeight;
        node.style.transition = "height " + Math.round(duration) + "ms cubic-bezier(0.2, 0, 0, 1)";
        node.style.height = to + "px";
        let finished = false;
        const done = () => {
            if (finished) return;
            finished = true;
            node.style.height = "";
            node.style.overflow = "";
            node.style.transition = "";
        };
        node.addEventListener("transitionend", (e) => { if (e.target === node) done(); }, { once: true });
        setTimeout(done, duration + 80);
    }

    function morph(node, mutate, ms) {
        const from = node && node.isConnected ? node.getBoundingClientRect().height : null;
        mutate();
        slide(node, from, ms);
    }

    return { h, icon, button, iconButton, n, pct, bytes, seconds, clock, tildePath, morph, slide };
})();

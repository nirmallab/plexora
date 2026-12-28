/**
 * roiState.js - the annotations the user is editing, and getting them saved.
 *
 * Edits are applied HERE FIRST and sent afterwards. A vertex has to follow the
 * cursor at 60fps; it cannot wait for a round trip, and a design where it does
 * is one where the drawing feels broken whenever the disk is slow. So the
 * client holds the authoritative working copy, the server holds the durable
 * one, and a revision number keeps them honest about which is which.
 *
 * Three consequences that shape everything below:
 *
 * **Every edit is an operation, applied twice.** Once locally by `applyLocal`,
 * once on the server by the same-named handler in operations.py. The two have
 * to agree, which is why the local one is a small explicit interpreter rather
 * than ad-hoc mutation scattered through the UI.
 *
 * **The queue is never dropped.** A failed save keeps its operations and keeps
 * accepting more; the user goes on drawing while the server is unreachable and
 * everything lands when it comes back. Losing an annotation because a laptop
 * slept is not an acceptable outcome, and neither is blocking the pen on it.
 * The one exception is a batch the server refused outright (a 4xx): sending it
 * again only repeats the refusal, so it leaves the queue (`refused`).
 *
 * **A conflict is a question, not an error.** Two tabs on one project both hold
 * a full copy and both autosave. Whoever saves second is told, and gets to
 * choose between the other tab's version and their own -- rather than silently
 * reinstating a stale world over regions somebody just drew.
 */
class RoiStore {

    constructor(ctx, api) {
        this.ctx = ctx;
        this.api = api;

        this.schemaVersion = 1;
        this.revision = 0;
        this.image = "default";
        this.categories = [];
        this.features = [];
        this.coordinateSpace = null;
        this.imageSize = [null, null];
        this.dimensionMismatch = false;
        this.storedImageSize = [null, null];

        this.selectionId = null;
        // Null until the project has a category. The panel adds "Undefined" to
        // a project with none (RoiSidebarController.ensureDefaultCategory), but
        // the user can still delete every category, so "nothing to draw into
        // yet" remains a state the tools handle.
        this.activeCategoryId = null;
        //: True once the server's state has been taken in. Nothing may be
        //: added on the project's behalf before then: an edit queued against
        //: revision 0 would conflict with what the load brings back.
        this.loaded = false;

        //: 'saved' | 'saving' | 'dirty' | 'failed' | 'conflict' | 'blocked'
        this.status = "saved";
        this.statusDetail = "";

        this.queue = [];
        //: Operations the server refused (a 4xx), out of the queue so they are
        //: not sent again. Their effect is still on screen until the next load.
        this.refused = [];
        this.undoStack = [];
        this.redoStack = [];

        this._flushTimer = null;
        this._retryTimer = null;
        this._retryDelay = 0;
        this._flushing = false;
        this._listeners = new Set();
        this._suspended = false;
        //: The operations that touched one of QC's regions, marked as they
        //: are applied (touchesQc) and announced once saved (announceQc).
        this._qcOps = new WeakSet();
        //: Counts every local edit queued and every save landed: a `load()`
        //: whose read was overtaken by either must not replace them.
        this._changeSeq = 0;
        //: Ids of the categories on screen but not saved: made here (by the
        //: user, as the default, or carried from the image before) and not
        //: yet used, or left empty. A region put in one saves it
        //: (materialise); one never used is never written.
        this.provisional = new Set();
    }

    //: How long after the last committed edit the batch goes out. Long enough
    //: that dragging four vertices in a row is one request, short enough that
    //: "Saved" appears while the user is still looking at the shape.
    static get SAVE_DELAY() { return 400; }

    //: Backoff for a save that could not be delivered at all (server down, laptop
    //: asleep, wifi gone). Capped so a session left open overnight reconnects
    //: within half a minute of the server coming back.
    static get RETRY_MIN() { return 2000; }
    static get RETRY_MAX() { return 30000; }

    // -- listeners -------------------------------------------------------

    onChange(fn) {
        this._listeners.add(fn);
        return () => this._listeners.delete(fn);
    }

    changed() {
        for (const fn of this._listeners) {
            try {
                fn(this);
            } catch (error) {
                console.error("ROI: a change listener failed", error);
            }
        }
    }

    // -- loading ---------------------------------------------------------

    /**
     * Take the server's state as the starting point.
     *
     * `_suspended` is up throughout: seeding uses the same setters live editing
     * does, and without it "load from the server" would immediately schedule
     * "save back to the server" -- the restore-then-write-back loop the core
     * sidebar guards against with isRestoring().
     */
    async load() {
        const seq = this._changeSeq;
        const result = await this.api.getState();
        // Categories not yet saved (no ROI in them) live only here: a reload
        // keeps them, unless the server now has one of the same name.
        const carried = this.categories.filter((c) => this.provisional.has(c.id));
        // An edit queued, or a save landed, while the read was on its way:
        // the reply is older than this panel. Taking it would wipe the queue
        // (or put the revision back, so the next save conflicts with itself).
        // Null: not loaded; the caller loads again once the store is clean.
        if (this.loaded && this._changeSeq !== seq) return null;
        this._suspended = true;
        try {
            if (!result.ok || !result.data.success) {
                window.PlexoraErrors?.report(new Error("roi load"), { component: "roi", action: "load" });
                this.setStatus("failed", result.data.error || "could not load annotations");
                return false;
            }
            const data = result.data;
            this.schemaVersion = data.schema_version;
            this.revision = data.revision;
            this.image = data.image || "default";
            this.categories = data.categories || [];
            this.features = data.features || [];
            this.coordinateSpace = data.coordinate_space || null;
            this.imageSize = data.image_size || [null, null];
            this.storedImageSize = data.stored_image_size || [null, null];
            this.dimensionMismatch = Boolean(data.dimension_mismatch);
            this.queue = [];
            this.refused = [];
            this.undoStack = [];
            this.redoStack = [];
            this.provisional.clear();
            const named = new Set(this.categories.map((c) => RoiStore.labelKey(c.label)));
            for (const category of carried) {
                if (named.has(RoiStore.labelKey(category.label))) continue;
                this.categories.push(category);
                this.provisional.add(category.id);
            }

            if (!this.categories.some((c) => c.id === this.activeCategoryId)) {
                this.activeCategoryId = (this.categories[0] || {}).id || null;
            }
            // Nothing is drawn and nothing may be edited while the stored
            // annotations belong to a different image than the one on screen.
            // They would render perfectly plausibly in the wrong places, which
            // is the failure mode worth refusing outright.
            this.setStatus(this.dimensionMismatch ? "blocked" : "saved", "");
            this.loaded = true;
            return true;
        } finally {
            this._suspended = false;
            this.changed();
        }
    }

    get editable() {
        return !this.dimensionMismatch && this.status !== "conflict";
    }

    // -- reading ---------------------------------------------------------

    category(id) {
        return this.categories.find((c) => c.id === id) || null;
    }

    feature(id) {
        return this.features.find((f) => f.id === id) || null;
    }

    get selected() {
        return this.selectionId ? this.feature(this.selectionId) : null;
    }

    get activeCategory() {
        return this.category(this.activeCategoryId) || this.categories[0] || null;
    }

    /** Categories in the order the panel lists them and the renderer draws them. */
    sortedCategories() {
        return [...this.categories].sort((a, b) => (a.sort_order - b.sort_order)
            || a.label.localeCompare(b.label));
    }

    countFor(categoryId) {
        return this.features.filter((f) => f.category_id === categoryId).length;
    }

    /** Whether this shape's geometry may be changed. A lock on the category
     *  applies to everything in it; a lock on either blocks moving, reshaping
     *  and deleting, but never renaming or reclassifying. */
    isLocked(feature) {
        if (!feature) return true;
        if (feature.locked) return true;
        const category = this.category(feature.category_id);
        return Boolean(category && category.locked);
    }

    isVisible(feature) {
        // Its own eye first, then the category's: hiding a category hides every
        // region in it, and one region can be hidden inside a shown category.
        if (!feature || feature.visible === false) return false;
        const category = this.category(feature.category_id);
        return !category || category.visible !== false;
    }

    /** What the renderer draws and what the pointer can hit: the same list, so
     *  a shape can never be invisible and still selectable. */
    visibleFeatures() {
        if (this.dimensionMismatch) return [];
        return this.features.filter((f) => this.isVisible(f));
    }

    // -- editing ---------------------------------------------------------

    select(id) {
        if (this.selectionId === id) return;
        this.selectionId = id;
        this.changed();
        // For a Guided Tutorial step waiting on a region being picked.
        if (id) RoiStore.announce("plexora:roi-selected", { id });
    }

    setActiveCategory(id) {
        if (!this.category(id) || this.activeCategoryId === id) return;
        this.activeCategoryId = id;
        this.changed();
    }

    /**
     * Apply an edit locally, record how to undo it, and queue it for the server.
     *
     * `entry` is {label, redo:[ops], undo:[ops]}. The redo ops are what gets
     * sent; the undo ops are what a Ctrl+Z sends INSTEAD -- undo is a new edit
     * at a new revision, never a rewind of the store. Rewinding would mean the
     * revision could go backwards, and the whole conflict check turns on it
     * only ever going forwards.
     */
    commit(entry) {
        if (!this.editable) return false;
        // What kind of edit, never which region or what it says (optional
        // telemetry). One count per user action, not per op.
        const counted = RoiStore.featureOf(entry.redo);
        if (counted) window.PlexoraTelemetry?.use(counted.feature, counted.how);
        for (const op of entry.redo) this.applyLocal(op);
        this.undoStack.push(entry);
        this.redoStack.length = 0;
        this.enqueue(entry.redo);
        this.changed();
        this.announceEdit(entry.redo);
        return true;
    }

    /**
     * What a user's edit did, as window events a Guided Tutorial step can wait
     * for (plugins/roi/tutorials): a category made, a region drawn, one hidden
     * or shown, one locked. Only from commit(): seeding the project's first
     * category, undo and redo are not the user doing the thing a step asks.
     * Kinds and ids only, never a name.
     */
    announceEdit(ops) {
        for (const op of ops) {
            const changes = op.changes || {};
            if (op.op === "category.create") {
                RoiStore.announce("plexora:roi-category-created", { id: op.category?.id });
            } else if (op.op === "roi.create" || op.op === "roi.bulk_create") {
                RoiStore.announce("plexora:roi-drawn", { count: op.features ? op.features.length : 1 });
            } else if (op.op === "roi.update_properties" || op.op === "category.update") {
                if (changes.locked === true) RoiStore.announce("plexora:roi-locked", { id: op.id });
                if ("visible" in changes) {
                    RoiStore.announce("plexora:roi-visibility", { id: op.id, visible: changes.visible !== false });
                }
            }
        }
    }

    /** What telemetry calls one edit: `{feature, how}`, or null for one that
     *  is not a region's (a category made or renamed, everything shown or
     *  hidden). `how` is the tool that drew a new region. */
    static featureOf(ops) {
        const regions = ops.filter((op) => op.op.startsWith("roi."));
        const created = regions.find((op) => op.op === "roi.create" || op.op === "roi.bulk_create");
        if (created) {
            const method = (created.feature || created.features?.[0])?.flags?.method;
            const how = { sam: "magic", magic: "magic", freehand: "brush", polygon: "polygon",
                          rectangle: "rectangle", ellipse: "ellipse" }[method];
            return { feature: "roi.region.create", how };
        }
        if (regions.some((op) => op.op === "roi.delete" || op.op === "roi.bulk_delete")
            || ops.some((op) => op.op === "category.delete" && op.orphans === "delete")) {
            return { feature: "roi.region.delete" };
        }
        const shownOnly = (op) => op.op === "roi.update_properties"
            && Object.keys(op.changes || {}).every((key) => key === "visible");
        return regions.some((op) => !shownOnly(op)) ? { feature: "roi.region.edit" } : null;
    }

    static announce(name, detail) {
        if (typeof window === "undefined" || typeof window.dispatchEvent !== "function"
                || typeof CustomEvent !== "function") return;
        window.dispatchEvent(new CustomEvent(name, { detail }));
    }

    /**
     * Apply and save ops that nobody can undo: the project's starting state,
     * not something the user did. Ctrl+Z on a fresh project taking away the
     * category it opened with would leave nothing to draw into.
     */
    seed(ops) {
        if (!this.editable) return false;
        for (const op of ops) this.applyLocal(op);
        this.enqueue(ops);
        this.changed();
        return true;
    }

    undo() {
        const entry = this.undoStack.pop();
        if (!entry || !this.editable) return false;
        for (const op of entry.undo) this.applyLocal(op);
        this.countHistory(entry, "undo");
        this.redoStack.push(entry);
        this.enqueue(entry.undo);
        this.changed();
        return true;
    }

    redo() {
        const entry = this.redoStack.pop();
        if (!entry || !this.editable) return false;
        for (const op of entry.redo) this.applyLocal(op);
        this.countHistory(entry, "redo");
        this.undoStack.push(entry);
        this.enqueue(entry.redo);
        this.changed();
        return true;
    }

    countHistory(entry, kind) {
        const name = entry.feature || RoiStore.featureOf(entry.redo)?.feature;
        if (name) window.PlexoraTelemetry?.friction(name, kind);
    }

    /**
     * The client's half of operations.py.
     *
     * Kept deliberately small and literal so the two can be read side by side.
     * The server re-validates everything; this exists so the screen updates now
     * rather than in a round trip's time.
     */
    applyLocal(op) {
        const image = op.image || this.image;
        if (image !== this.image && op.op.startsWith("roi.")) return;
        if (this.touchesQc(op)) this._qcOps.add(op);

        switch (op.op) {
            case "category.create":
                this.categories.push({ ...op.category });
                break;
            case "category.update": {
                const category = this.category(op.id);
                if (category) Object.assign(category, op.changes);
                break;
            }
            case "category.delete": {
                if (op.orphans === "delete") {
                    this.features = this.features.filter((f) => f.category_id !== op.id);
                } else if (op.reassign_to) {
                    // No default target: the server refuses a reassign without
                    // one, so guessing here would only put the two copies out
                    // of step for as long as the round trip takes.
                    for (const feature of this.features) {
                        if (feature.category_id === op.id) feature.category_id = op.reassign_to;
                    }
                }
                this.categories = this.categories.filter((c) => c.id !== op.id);
                if (this.activeCategoryId === op.id) {
                    this.activeCategoryId = (this.categories[0] || {}).id || null;
                }
                break;
            }
            case "roi.create":
                this.features.push({ ...op.feature });
                break;
            case "roi.update_geometry": {
                const feature = this.feature(op.id);
                if (feature) {
                    feature.geometry = op.geometry;
                    if (op.flags) feature.flags = op.flags;
                }
                break;
            }
            case "roi.update_properties": {
                const feature = this.feature(op.id);
                if (feature) {
                    Object.assign(feature, op.changes);
                    // "Every plane" is stored as no extent at all, as the
                    // server stores it (schema.normalize_extent).
                    const extent = op.changes?.extent;
                    if (op.changes && "extent" in op.changes
                            && (!extent || extent.kind === "all")) delete feature.extent;
                }
                break;
            }
            case "roi.set_solid": {
                // The server's _roi_set_solid: a solid brings its own planes
                // (the extent follows from it); a flat region is left on the
                // op's extent, "every plane" stored as none.
                const feature = this.feature(op.id);
                if (!feature) break;
                if (op.geometry) feature.geometry = op.geometry;
                if (op.flags) feature.flags = op.flags;
                if (op.solid) {
                    feature.solid = op.solid;
                    feature.extent = RoiStore.solidExtent(op.solid);
                } else {
                    delete feature.solid;
                    if (op.extent && op.extent.kind !== "all") feature.extent = op.extent;
                    else delete feature.extent;
                }
                break;
            }
            case "roi.delete":
                this.features = this.features.filter((f) => f.id !== op.id);
                if (this.selectionId === op.id) this.selectionId = null;
                break;
            case "roi.bulk_delete": {
                const ids = new Set(op.ids || []);
                this.features = this.features.filter((f) => !ids.has(f.id));
                if (ids.has(this.selectionId)) this.selectionId = null;
                break;
            }
            case "roi.bulk_create":
                for (const category of op.categories || []) {
                    if (!this.category(category.id)) this.categories.push({ ...category });
                }
                for (const feature of op.features || []) {
                    if (!this.feature(feature.id)) this.features.push({ ...feature });
                }
                break;
            default:
                console.warn("ROI: unknown operation", op.op);
        }
    }

    /**
     * Whether an operation touches one of QC's regions. QC keeps them as
     * ordinary ROIs in categories of its own, `qc_*` (plugins/qc), and works
     * out which cells it calls from them -- so an edit to one here moves
     * those calls. Asked before the operation is applied, while a region
     * being deleted still says which category it was in.
     */
    touchesQc(op) {
        const qc = (id) => String(id || "").startsWith("qc_");
        const inQc = (id) => qc(this.feature(id)?.category_id);
        switch (op.op) {
            case "category.update":
            case "category.delete":
                return qc(op.id) || qc(op.reassign_to);
            case "roi.create":
                return qc(op.feature?.category_id);
            case "roi.update_geometry":
            case "roi.delete":
                return inQc(op.id);
            case "roi.update_properties":
                return inQc(op.id) || qc(op.changes?.category_id);
            case "roi.bulk_delete":
                return (op.ids || []).some(inQc);
            case "roi.bulk_create":
                return (op.features || []).some((feature) => qc(feature.category_id));
            default:
                return false;
        }
    }

    /** Saved `ops` that touched a QC region (touchesQc) tell the page QC's
     *  calls may have moved (`plexora:qc-changed`, core's numericData.js).
     *  After the save, never before: the server derives the calls from what
     *  it has stored. */
    announceQc(ops) {
        if (ops.some((op) => this._qcOps.has(op))) {
            window.PlexoraQcChanged?.announce(this.ctx.datasource);
        }
    }

    // -- saving ----------------------------------------------------------

    /** A category's name as two categories are matched by: case and outer
     *  spaces ignored. */
    static labelKey(label) {
        return String(label || "").trim().toLowerCase();
    }

    /** Add a category that is not saved until it has an ROI: one carried from
     *  the image before, or the panel's default. See `provisional`. */
    addProvisional(category) {
        if (!category || this.category(category.id)) return false;
        this.categories.push({ ...category });
        this.provisional.add(category.id);
        this.changed();
        return true;
    }

    isProvisional(id) {
        return this.provisional.has(id);
    }

    /** QC's categories are QC's to make and keep (qcDraw.js); this rule leaves them be. */
    static isQc(id) {
        return String(id || "").startsWith("qc_");
    }

    /**
     * The ops to send for `ops`: no ROI category is kept without an ROI in it
     * (owner, 2026-12-20).
     *
     * A category made here -- by the user, as the default, or carried from
     * the image before -- is not sent until a region is put in it; then it
     * goes first, as it now stands (renamed or recoloured meanwhile, the save
     * carries that). Edits to one still unused are not sent: they are in the
     * category on screen already. Deleting one drops it.
     *
     * A saved category this image's edits leave empty is taken off the server
     * (orphans 'if_empty': only if no other image has an ROI in it) and stays
     * on screen unsaved, so drawing in it again saves it again ('if_missing':
     * the server may have kept it for another image).
     */
    materialise(ops) {
        const out = [];
        const need = (id) => {
            if (!id || !this.provisional.has(id)) return;
            this.provisional.delete(id);
            const category = this.category(id);
            if (category) out.push({ op: "category.create", category: { ...category }, if_missing: true });
        };
        for (const op of ops) {
            switch (op.op) {
                case "category.create": {
                    const id = op.category?.id;
                    if (!RoiStore.isQc(id) && !this.countFor(id)) {
                        if (this.category(id)) this.provisional.add(id);
                        continue;
                    }
                    this.provisional.delete(id);
                    break;
                }
                case "category.update":
                    if (this.provisional.has(op.id)) continue;
                    break;
                case "category.delete":
                    if (this.provisional.has(op.id)) {
                        this.provisional.delete(op.id);
                        continue;
                    }
                    need(op.reassign_to);
                    break;
                case "roi.create":
                    need(op.feature?.category_id);
                    break;
                case "roi.bulk_create":
                    for (const feature of op.features || []) need(feature.category_id);
                    break;
                case "roi.update_properties":
                    need(op.changes?.category_id);
                    break;
                default:
                    break;
            }
            out.push(op);
        }
        // A region in this batch puts its category to use, whether or not it
        // is on screen yet.
        const used = new Set();
        for (const op of out) {
            if (op.op === "roi.create") used.add(op.feature?.category_id);
            else if (op.op === "roi.bulk_create") (op.features || []).forEach((f) => used.add(f.category_id));
            else if (op.op === "roi.update_properties") used.add(op.changes?.category_id);
        }
        out.push(...this.emptied(used));
        return out;
    }

    /** Deletes for the saved categories with no ROI on this image, which then
     *  stay on screen unsaved (materialise). */
    emptied(used = new Set()) {
        const ops = [];
        for (const category of this.categories) {
            if (RoiStore.isQc(category.id) || this.provisional.has(category.id)) continue;
            if (used.has(category.id) || this.countFor(category.id)) continue;
            this.provisional.add(category.id);
            ops.push({ op: "category.delete", id: category.id, orphans: "if_empty" });
        }
        return ops;
    }

    /** Take the empty categories a project was saved with off the server
     *  (materialise); they stay on screen for this visit. */
    tidy() {
        if (!this.loaded || !this.editable) return false;
        const ops = this.emptied();
        if (!ops.length) return false;
        this.enqueue(ops, { ready: true });
        return true;
    }

    enqueue(ops, { ready = false } = {}) {
        if (this._suspended) return;
        if (!ready) ops = this.materialise(ops);
        if (!ops.length) {
            this.changed();
            return;
        }
        this._changeSeq += 1;
        this.queue.push(...ops);
        this.setStatus("dirty", "");
        this.scheduleFlush();
    }

    scheduleFlush(delay = RoiStore.SAVE_DELAY) {
        if (this._flushTimer) clearTimeout(this._flushTimer);
        this._flushTimer = setTimeout(() => {
            this._flushTimer = null;
            this.flush();
        }, delay);
    }

    /**
     * Send everything queued as one request.
     *
     * One request rather than one per operation, and the whole queue rather
     * than a slice: the server applies a batch atomically, so a batch either
     * lands entirely or changes nothing, and there is never a half-applied edit
     * to reason about.
     */
    async flush() {
        if (this._flushing || !this.queue.length) return;
        if (this.status === "conflict" || this.dimensionMismatch) return;

        this._flushing = true;
        const batch = this.queue.slice();
        const baseRevision = this.revision;
        this.setStatus("saving", "");
        const task = window.PlexoraStatus?.begin("Saving ROIs");

        let result;
        try {
            result = await this.api.postOperations(baseRevision, batch);
        } catch (error) {
            // Never delivered: the operations are still ours and still valid.
            // Keep them, back off, and let the user go on drawing.
            task?.done();
            this._flushing = false;
            this.setStatus("dirty", "not saved yet -- retrying");
            this.scheduleRetry();
            return;
        }

        this._flushing = false;

        if (result.ok && result.data.success) {
            this.queue.splice(0, batch.length);
            this._changeSeq += 1;
            this.revision = result.data.revision;
            this._retryDelay = 0;
            task?.done();
            this.announceQc(batch);
            this.setStatus(this.queue.length ? "dirty" : "saved", "");
            if (this.queue.length) this.scheduleFlush(0);
            return;
        }

        if (result.status === 409) {
            // Somebody else wrote first. Freeze the queue -- replaying it over
            // their work is exactly the silent overwrite this check exists to
            // stop -- and ask.
            task?.fail("ROI conflict");
            this.revision = result.data.revision ?? this.revision;
            this.setStatus("conflict", "");
            return;
        }

        if (result.status === 422) {
            task?.fail("ROI image changed");
            this.dimensionMismatch = true;
            this.storedImageSize = result.data.stored_image_size || this.storedImageSize;
            this.setStatus("blocked", result.data.error || "");
            return;
        }

        // A 4xx means the operations themselves are wrong, so retrying sends the
        // same rejection forever. Keep the local geometry and say so -- the
        // export button is the way out and it works from local state -- but take
        // the refused batch out of the queue: the server applies a batch whole,
        // so left there it would ride along with every later edit and take each
        // of them down with it. Edits queued meanwhile go out on their own.
        this.queue.splice(0, batch.length);
        this.refused.push(...batch);
        task?.fail("ROI save failed");
        window.PlexoraErrors?.report(new Error("roi save"), { component: "roi", action: "save" });
        this.setStatus("failed", result.data.error || "the server rejected this change");
        if (this.queue.length) this.scheduleFlush();
    }

    scheduleRetry() {
        this._retryDelay = this._retryDelay
            ? Math.min(this._retryDelay * 2, RoiStore.RETRY_MAX)
            : RoiStore.RETRY_MIN;
        if (this._retryTimer) clearTimeout(this._retryTimer);
        this._retryTimer = setTimeout(() => {
            this._retryTimer = null;
            if (this._retryDelay >= RoiStore.RETRY_MAX) {
                this.setStatus("failed", "cannot reach the server -- still retrying");
            }
            this.flush();
        }, this._retryDelay);
    }

    setStatus(status, detail) {
        if (this.status === status && this.statusDetail === detail) return;
        this.status = status;
        this.statusDetail = detail || "";
        this.changed();
    }

    get hasUnsavedWork() {
        return this.queue.length > 0 || this.status === "conflict";
    }

    /** Whether the server holds exactly what this panel shows: nothing queued
     *  or in flight, no conflict, no edit the server refused. */
    get inStepWithServer() {
        return !this.queue.length && !this._flushing && !this.refused.length
            && !this.dimensionMismatch && this.status !== "conflict";
    }

    /**
     * Send what is queued now, rather than after the debounce, and wait for
     * it: for a write that reads the server's regions (Map to cells, Save to
     * file, From cells). Resolves `inStepWithServer`.
     */
    async settle() {
        const landed = async () => {
            while (this._flushing) await new Promise((resolve) => setTimeout(resolve, 50));
        };
        for (let round = 0; round < 3; round++) {
            await landed();
            if (!this.queue.length) break;
            if (this._flushTimer) clearTimeout(this._flushTimer);
            this._flushTimer = null;
            const revision = this.revision;
            await this.flush();
            // Not delivered (unreachable, a conflict, refused): no use asking again.
            if (this.revision === revision) break;
        }
        await landed();
        // A debounce cleared above and no save started: put it back.
        if (this.queue.length && !this._flushTimer && !this._retryTimer
                && this.status !== "conflict" && !this.dimensionMismatch) {
            this.scheduleFlush();
        }
        return this.inStepWithServer;
    }

    // -- conflict resolution ---------------------------------------------

    /** Take the other session's version. Local edits that never landed are
     *  discarded, which is why the panel offers the export beside it. */
    async reloadRemote() {
        this.queue = [];
        this._retryDelay = 0;
        this.status = "saved";
        this.selectionId = null;
        return this.load();
    }

    /** Get this session's work out to a file first, then take the remote one.
     *  Built from local state rather than the server's, because the server's is
     *  precisely the version that does not have these edits in it. */
    async keepMineAndExport() {
        this.exportLocal();
        return this.reloadRemote();
    }

    /**
     * The emergency export: the same document the server produces, built here.
     *
     * Works when the server does not: a failed save, a conflict, a changed
     * image. That is the whole point of it -- the moments a user most needs
     * their annotations out of the tab are the moments the normal path is the
     * thing that is broken.
     */
    exportLocal() {
        const document = this.toGeoJSON();
        const blob = new Blob([JSON.stringify(document, null, 2)],
            { type: "application/geo+json" });
        RoiApi.saveBlob(blob, `${this.ctx.datasource}_rois.geojson`);
    }

    toGeoJSON() {
        const categories = Object.fromEntries(this.categories.map((c) => [c.id, c]));
        return {
            type: "FeatureCollection",
            plexora: {
                schema_version: this.schemaVersion,
                datasource: this.ctx.datasource,
                exported_at: new Date().toISOString(),
                coordinate_space: this.coordinateSpace,
                categories: this.categories,
            },
            features: this.features.map((feature) => {
                const category = categories[feature.category_id] || {};
                return {
                    type: "Feature",
                    id: feature.id,
                    geometry: feature.geometry,
                    properties: {
                        name: feature.name || "",
                        category_id: feature.category_id,
                        category: category.label || "",
                        category_color: category.color || "",
                        locked: Boolean(feature.locked),
                        visible: feature.visible !== false,
                        created_at: feature.created_at || null,
                        updated_at: feature.updated_at || null,
                        source_roi_id: feature.source_roi_id || null,
                    },
                };
            }),
        };
    }

    // -- teardown --------------------------------------------------------

    destroy() {
        if (this._flushTimer) clearTimeout(this._flushTimer);
        if (this._retryTimer) clearTimeout(this._retryTimer);
        this._flushTimer = this._retryTimer = null;
        this._listeners.clear();
    }

    /** The planes a solid covers (the server's schema.solid_extent). */
    static solidExtent(solid) {
        const t = solid.t || 0;
        let z0;
        let z1;
        if (solid.kind === "contours" || solid.kind === "labels") {
            const zs = Object.keys(solid.planes || {}).map(Number).sort((a, b) => a - b);
            [z0, z1] = [zs[0], zs[zs.length - 1]];
        } else {
            z0 = Math.max(0, Math.floor(solid.z - solid.rz) + 1);
            z1 = Math.max(z0, Math.ceil(solid.z + solid.rz) - 1);
        }
        return z0 === z1 ? { kind: "plane", z: z0, t } : { kind: "slab", z0, z1, t };
    }

    /** A short, unique-enough id. Generated on the client so a shape exists the
     *  moment it is drawn instead of after a round trip -- the server rejects a
     *  duplicate rather than trusting it. */
    static newId(prefix) {
        const uuid = (window.crypto && window.crypto.randomUUID)
            ? window.crypto.randomUUID()
            : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
        return `${prefix}-${uuid}`;
    }
}

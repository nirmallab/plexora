// Clustering's Related clusters view, drawn by the page from what the server sends (server/related.py: each
// cluster's mean of each marker on the layer the heatmap reads, the default markers, and the tree built from them
// with correlation distance and average linkage).
//
// Rows are the clusters in the tree's order, the tree drawn at their left: each row a group colour strip, the
// cluster's swatch and id, its suggested name, a small heatmap of the markers shown (each marker z-scored across
// the clusters, blue low to red high), the stability check's dot, and its cells at the right end. A slider cuts the
// tree; the groups of two or more at the cut are listed under the plot, where a person names them, keeps a cluster
// apart, or brings any cluster into a group. Those changes are kept by cluster, so they stay when the cut moves.
//
// "Merge N groups" merges by naming: each member's name in the Name the clusters step on this column (a Name groups
// step, `params.names = {cluster: name}`; the same name on several joins them, tl.rename). The step is added when
// there is none, then saved and run. Nothing is reclustered. Clusters that already share a name there are shown
// as merged; Undo puts back each member's name from before the merge (kept in the view's `prior`), or none.
//
// Related cell types (Cell types from gates) has the merges a person makes at once right under the plot: every
// "(likely)" type into its type, and the kinds of one type into it (`payload.likely`, `payload.parents`, from
// related.families). They are the same merge by naming, with the same Undo.
//
// Everything the person sets is kept with the view (`cut`, `apart`, `joined`, `group_names`, `prior`), so a reload
// shows the same cut. The model functions are plain and tested under node (`ScimapRelated.model`).
//
// Public: ScimapRelated.render(args) -> node; ScimapRelated.model.

window.ScimapRelated = (function () {
    "use strict";

    //: Where the tree is cut when no one moved the slider: under half its height.
    const DEFAULT_CUT = 45;
    //: From this many markers (or cell types) the list picker is two columns with a search.
    const LARGE_PANEL = 10;
    // The colour strip of each proposed group, in turn.
    const GROUP_INK = ["#2F6DB5", "#C2621B", "#3B8C6E", "#8E5BB5", "#B8860B", "#1F7A8C", "#A14A76", "#5B6B2F"];
    // The stability check's words (the Suggested names table's Stable column) and their dots.
    const STABLE = {
        held: ["Holds together", "#5C9A75"],
        partly: ["Partly", "#D9A441"],
        between: ["Sits between", "#9A6A1C"],
        loose: ["Not re-found", "#C8553D"],
    };
    // A name in a row, at most this long (its full text on hover).
    const NAME_CHARS = 26;

    // -- the model ---------------------------------------------------------------------------------------------

    /** The tree from scipy's linkage (`[[a, b, height, size], ...]`) over `n` leaves: `{h, leaves, a, b}`; the
     *  root's `leaves` are the rows' order. One leaf: that leaf. */
    function tree(linkage, n) {
        const nodes = [];
        for (let i = 0; i < n; i += 1) nodes.push({ h: 0, leaves: [i] });
        (linkage || []).forEach(([a, b, height]) => {
            const A = nodes[a];
            const B = nodes[b];
            nodes.push({ a: A, b: B, h: Number(height) || 0, leaves: A.leaves.concat(B.leaves) });
        });
        return nodes.length ? nodes[nodes.length - 1] : { h: 0, leaves: [] };
    }

    /** The tree cut at height `t`: `{base: {leaf: part}, parts: [[leaf, ...]]}`, in the rows' order. */
    function cutAt(root, t) {
        const base = {};
        const parts = [];
        const walk = (nd) => {
            if (!nd.a || nd.h <= t) {
                nd.leaves.forEach((l) => { base[l] = parts.length; });
                parts.push(nd.leaves.slice());
            } else {
                walk(nd.a);
                walk(nd.b);
            }
        };
        if (root.leaves.length) walk(root);
        return { base, parts };
    }

    const clampCut = (v) => {
        const x = Number(v);
        return Number.isFinite(x) ? Math.min(100, Math.max(0, x)) : DEFAULT_CUT;
    };

    /** The number of groups the tree makes at `cut` (0-100 of its height). */
    function groupsAt(root, cut) {
        return cutAt(root, (clampCut(cut) / 100) * (root.h || 0)).parts.length;
    }

    /** The cut (0-100) that makes `k` groups: halfway between the joins it keeps and the one it would make next, so
     *  the slider can say a count while the cut stays stored as before. Joins at one height make the same count. */
    function cutFor(root, k) {
        const n = root.leaves.length;
        const top = root.h || 0;
        if (!top || n < 2) return DEFAULT_CUT;
        const hs = [];
        const walk = (nd) => { if (nd.a) { hs.push(nd.h); walk(nd.a); walk(nd.b); } };
        walk(root);
        hs.sort((a, b) => a - b);
        const joins = n - Math.min(n, Math.max(1, Math.round(Number(k) || 1)));
        if (joins >= hs.length) return 100;
        const t = joins === 0 ? hs[0] / 2 : (hs[joins - 1] + hs[joins]) / 2;
        return Math.round((t / top) * 1000) / 10;
    }

    /** The groups a cut proposes with the person's changes on top. `clusters`: the ids, in the server's order;
     *  `root`: their tree. `state`: `{cut (0-100), apart: [id], joined: {id: id or "@made"}, made: [made],
     *  merged: [id]}`; `made` the groups a person started with New group, which a row joins as "@made". Returns
     *  `{t, parts, groups, groupOf, madeOf, pending}`: `parts` every cut part (ids), `groups` the lists of two or
     *  more ids to merge (merged clusters left out), in the rows' order, `groupOf` each grouped id's index in
     *  `groups`, `madeOf` a made group's id by its index there, and `pending` the made groups not yet two rows
     *  (`{made, members}`), which have a card but nothing to merge. */
    function proposal(clusters, root, state) {
        const s = state || {};
        const ids = clusters.map(String);
        const index = new Map(ids.map((c, i) => [c, i]));
        const t = (clampCut(s.cut === undefined || s.cut === null ? DEFAULT_CUT : s.cut) / 100) * (root.h || 0);
        const { base, parts } = cutAt(root, t);
        const g = Object.assign({}, base);
        let next = parts.length;
        // `held`: rows no cut groups (cells with no type), kept apart without being a change the person made.
        const alone = (s.apart || []).concat((s.held || []).filter((id) => !(s.apart || []).map(String).includes(String(id))));
        alone.forEach((id) => {
            const i = index.get(String(id));
            if (i !== undefined) { g[i] = next; next += 1; }
        });
        // Each group's identity, which moving one row does not change: the cut part it grew from, the row kept
        // apart that leads it, or the made group.
        const identity = {};
        parts.forEach((p, k) => { identity[k] = "p:" + p.map((l) => ids[l]).join("|"); });
        alone.forEach((id) => { const i = index.get(String(id)); if (i !== undefined) identity[g[i]] = "a:" + String(id); });
        const made = (s.made || []).map(String);
        const madeAt = {};
        const madeKey = {};
        made.forEach((m) => { madeAt[m] = next; madeKey[next] = m; identity[next] = "@" + m; next += 1; });
        // Added to another cluster's group: follows that cluster wherever the cut puts it (a chain resolves in turn);
        // added to a made group ("@made"): in that group.
        const joined = Object.entries(s.joined || {}).map(([k, v]) => {
            const to = String(v);
            return to.charAt(0) === "@" ? [index.get(String(k)), null, madeAt[to.slice(1)]] : [index.get(String(k)), index.get(to), null];
        }).filter(([i, a, m]) => i !== undefined && (m !== undefined && m !== null ? true : a !== undefined && i !== a));
        for (let pass = 0; pass <= joined.length; pass += 1) {
            let moved = false;
            joined.forEach(([i, a, m]) => {
                const want = m !== null && m !== undefined ? m : g[a];
                if (g[i] !== want) { g[i] = want; moved = true; }
            });
            if (!moved) break;
        }
        const merged = new Set((s.merged || []).map(String));
        const byKey = new Map();
        root.leaves.forEach((l) => {
            if (merged.has(ids[l])) return;
            if (!byKey.has(g[l])) byKey.set(g[l], []);
            byKey.get(g[l]).push(ids[l]);
        });
        const groups = [];
        const madeOf = {};
        const keys = [];
        const pending = [];
        const seen = new Set();
        byKey.forEach((members, key) => {
            const m = madeKey[key];
            if (m !== undefined) seen.add(m);
            if (members.length > 1) {
                if (m !== undefined) madeOf[groups.length] = m;
                keys.push(identity[key] || "g:" + key);
                groups.push(members);
            } else if (m !== undefined) {
                pending.push({ made: m, members });
            }
        });
        made.forEach((m) => { if (!seen.has(m)) pending.push({ made: m, members: [] }); });
        const groupOf = {};
        groups.forEach((m, k) => m.forEach((id) => { groupOf[id] = k; }));
        return { t, parts: parts.map((p) => p.map((l) => ids[l])), groups, groupOf, madeOf, keys, pending };
    }

    /** One row taken out of its group, whatever it was joined to: `{joined, apart}` without it. Rows added to its
     *  group follow the row they were dropped on, so those that followed this one follow another row that stays;
     *  when none stays but them, the first is that row. */
    function detached(clusters, root, state, id) {
        const s = state || {};
        const out = String(id);
        const joined = Object.assign({}, s.joined || {});
        const apart = (s.apart || []).map(String).filter((x) => x !== out);
        delete joined[out];
        const mine = Object.keys(joined).filter((k) => String(joined[k]) === out);
        if (mine.length) {
            const follows = (k) => {
                const seen = new Set();
                for (let at = String(k); joined[at] !== undefined && !seen.has(at); at = String(joined[at])) {
                    if (String(joined[at]) === out) return true;
                    seen.add(at);
                }
                return false;
            };
            const members = proposal(clusters, root, s).groups.find((m) => m.includes(out)) || [];
            const stays = members.find((m) => m !== out && !follows(m));
            const lead = stays === undefined ? mine[0] : stays;
            mine.forEach((k) => { joined[k] = lead; });
            if (stays === undefined) {
                delete joined[lead];
                if (!apart.includes(lead)) apart.push(lead);
            }
        }
        return { joined, apart };
    }

    /** A group's key for the name typed for it: its ids, sorted. */
    function groupKey(members) {
        return members.map(String).slice().sort((a, b) => a.localeCompare(b, undefined, { numeric: true })).join("|");
    }

    /** The merges already in Name the clusters: every name two or more of these clusters share, and a "(likely)" cell
     *  type given its type's name (`likely`: {label: type}). */
    function mergedGroups(names, clusters, likely) {
        const by = new Map();
        (clusters || []).forEach((c) => {
            const v = String((names || {})[String(c)] || "").trim();
            if (!v) return;
            if (!by.has(v)) by.set(v, []);
            by.get(v).push(String(c));
        });
        return Array.from(by.entries()).filter(([name, m]) => m.length > 1 || (likely || {})[m[0]] === name)
            .map(([name, members]) => ({ name, members }));
    }

    /** The merges made at once: `{likely: [{name, members}], parents: [{name, members}]}`, those `names` has already
     *  left out. A "(likely)" type goes where its type went; one with a name already keeps it. */
    function quickMerges(payload, names) {
        const ids = (payload.clusters || []).map(String), now = (id) => String((names || {})[id] || "").trim();
        const likely = payload.likely || {}, by = new Map();
        ids.forEach((id) => {
            const type = likely[id];
            if (!type || (now(id) && now(id) !== id)) return;
            if (!by.has(type)) by.set(type, ids.includes(type) ? [type] : []);
            by.get(type).push(id);
        });
        return { likely: Array.from(by.entries()).map(([type, members]) => ({ name: now(type) || type, members })),
            parents: (payload.parents || []).filter((p) => !p.members.every((id) => now(id) === p.name)) };
    }

    /** Merging is naming: each member gets the group's name; the name it had before is kept in `prior` ("" for
     *  none) for Undo. Returns `{names, prior}`, new objects. */
    function mergeNames(names, prior, groups) {
        const out = Object.assign({}, names || {});
        const kept = Object.assign({}, prior || {});
        (groups || []).forEach((grp) => grp.members.forEach((m) => {
            const id = String(m);
            if (!Object.prototype.hasOwnProperty.call(kept, id)) kept[id] = String(out[id] || "");
            out[id] = grp.name;
        }));
        return { names: out, prior: kept };
    }

    /** Undo of a merge: each member's name from before it, or no name. Returns `{names, prior}`. */
    function undoNames(names, prior, members) {
        const out = Object.assign({}, names || {});
        const kept = Object.assign({}, prior || {});
        (members || []).forEach((m) => {
            const id = String(m);
            const before = kept[id];
            if (before) out[id] = before;
            else delete out[id];
            delete kept[id];
        });
        return { names: out, prior: kept };
    }

    /** The person's changes to the cut, in words: kept apart, added to a group. */
    function changes(state, nameOf) {
        const s = state || {};
        const said = (id) => {
            const rec = nameOf ? nameOf(id) : null;
            return String(id) + (rec && rec.name ? " (" + rec.name + ")" : "");
        };
        return (s.apart || []).map((id) => ({ kind: "apart", id: String(id), text: said(id) + " kept apart" }))
            .concat(Object.entries(s.joined || {}).map(([id, to]) => ({ kind: "joined", id: String(id),
                text: said(id) + (String(to).charAt(0) === "@" ? " added to a new group" : " added to the group of " + to) })));
    }

    // -- drawing helpers ---------------------------------------------------------------------------------------

    const esc = (t) => String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    const cut = (t, k) => (t.length > k ? t.slice(0, k - 1) + "…" : t);
    const short = (v) => (window.ScimapFormat ? window.ScimapFormat.short(v) : String(v));
    const exact = (v) => (window.ScimapFormat ? window.ScimapFormat.exact(v) : String(v));

    // Blue low, near-white at the mean, red high: the matrix's diverging map, clipped at two deviations.
    const LO = [59, 111, 182];
    const MID = [244, 245, 247];
    const HI = [181, 67, 47];
    function heat(z) {
        const u0 = Math.max(-1, Math.min(1, (Number(z) || 0) / 2));
        const to = u0 < 0 ? LO : HI;
        const u = Math.abs(u0);
        return "rgb(" + MID.map((c, i) => Math.round(c + (to[i] - c) * u)).join(",") + ")";
    }

    /** The most common suggestion in a group, the names in order of how many share them. */
    function suggestions(members, nameOf) {
        const count = new Map();
        members.forEach((id) => {
            const rec = nameOf ? nameOf(id) : null;
            // "Epithelial (1)" and "Epithelial (2)" are one name told apart only while they are apart.
            const name = rec && rec.name ? (members.length > 1 ? String(rec.name).replace(/ \(\d+\)$/, "") : String(rec.name)) : null;
            if (name && name !== "Unknown") count.set(name, (count.get(name) || 0) + 1);
        });
        return Array.from(count.keys()).sort((a, b) => count.get(b) - count.get(a));
    }

    /** The marker that differs most inside a group: the largest difference of the means (log scale). Compared by
     *  cell types (Related neighborhoods), the cell type whose share differs most, in percentage points. */
    function mostDifferent(members, payload) {
        const index = new Map(payload.clusters.map((c, i) => [String(c), i]));
        const rows = members.map((id) => index.get(String(id))).filter((i) => i !== undefined);
        let best = null;
        (payload.markers || []).forEach((m, j) => {
            const vals = rows.map((i) => Number(payload.means[i][j]));
            if (vals.some((v) => !Number.isFinite(v))) return;
            const logOf = (v) => (payload.compare === "kinds" ? 100 * v : payload.logged ? v : Math.log1p(Math.max(0, v)));
            let hi = 0;
            let lo = 0;
            vals.forEach((v, k) => { if (logOf(v) > logOf(vals[hi])) hi = k; if (logOf(v) < logOf(vals[lo])) lo = k; });
            const d = logOf(vals[hi]) - logOf(vals[lo]);
            if (!best || d > best.d) best = { marker: m, d, hi: String(members[hi]), lo: String(members[lo]) };
        });
        return best;
    }

    // -- the view ------------------------------------------------------------------------------------------------

    /**
     * args: {payload, opts, keep(patch), cell, ctx, colorOf(id, i), nameOf(id), stable: {id: {call, stability,
     * between}} | null}. `keep` stores the view's own settings (ScimapViews.keep); nothing here asks the server.
     */
    function render(args) {
        const { h, button } = window.ScimapDom;
        const U = window.ScimapUi;
        const payload = args.payload;
        const ctx = args.ctx || {};
        const cell = args.cell || {};
        const column = payload.column;
        // What the rows and columns are: clusters and markers, or neighborhoods and cell types (related.WORDS).
        const WORDS = Object.assign({ group: "cluster", groups: "clusters", feature: "marker", features: "markers",
            step: "Name the clusters", scale: "Mean expression, scaled per marker" }, payload.words || {});
        const kinds = payload.compare === "kinds";
        // Cell types are their own names: shown whole, and a group is named by what its members are kinds of.
        const types = Boolean(payload.likely);
        const nameOf = args.nameOf || (() => null);
        const typeOf = types ? (id) => ({ name: payload.likely[id] || String(id) }) : nameOf;
        const ID_CHARS = types ? 32 : 12;
        const Cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
        const colorOf = args.colorOf || (() => "#98A2B3");
        const clusters = (payload.clusters || []).map(String);
        const cellsOf = new Map(clusters.map((c, i) => [c, Number((payload.cells || [])[i]) || 0]));
        const root = tree((payload.tree || {}).linkage, clusters.length);
        const local = { focus: null, focusName: null, drag: null, opts: Object.assign({}, args.opts || {}) };
        const node = h("div.sm-related");

        const keep = (patch) => {
            Object.entries(patch).forEach(([k, v]) => {
                if (v === null || v === undefined || (Array.isArray(v) && !v.length) ||
                    (typeof v === "object" && !Array.isArray(v) && !Object.keys(v).length)) delete local.opts[k];
                else local.opts[k] = v;
            });
            if (args.keep) args.keep(patch);
        };
        const notebook = () => (ctx.notebook ? ctx.notebook() : ctx.nb) || { cells: [] };
        // Name the clusters (or neighborhoods): the first Name groups step on this column, on the same data.
        const nameStep = () => (notebook().cells || []).find((c) => c.tool === "name_groups" &&
            (c.params || {}).source === column && (c.data_id || "main") === (cell.data_id || "main")) || null;
        const typedNames = () => Object.assign({}, ((nameStep() || {}).params || {}).names || {});

        function state() {
            const merged = mergedGroups(typedNames(), clusters, payload.likely);
            return { cut: local.opts.cut, apart: local.opts.apart || [], joined: local.opts.joined || {},
                made: local.opts.made || [], held: payload.untyped || [], merged: merged.flatMap((g) => g.members), mergedGroups: merged };
        }

        // The slider stays put while it is dragged: only what it cuts is drawn again.
        const body = h("div.sm-related-body");

        // Every chip glides from where it was to where it lands (into a group, or down into Not in a group).
        const reduced = () => Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
        const chipsAt = () => {
            const at = new Map();
            if (typeof body.querySelectorAll !== "function") return at;
            body.querySelectorAll("[data-chip]").forEach((el) => at.set(el.getAttribute("data-chip"), el.getBoundingClientRect()));
            return at;
        };
        // The cards keep their places while rows move between them (owner, 2026-12-16): a card stays where it was,
        // a new one goes last, and its colour (here and in the tree) goes with it. A new cut starts a new order.
        function ordered(plan) {
            const entries = plan.groups.map((members, k) => ({ key: plan.keys[k], members, k, made: plan.madeOf[k] }))
                .concat(plan.pending.map((p) => ({ key: "@" + p.made, members: p.members, k: null, made: p.made })));
            if (local.orderCut !== plan.t) { local.order = []; local.inks = {}; local.orderCut = plan.t; }
            const pos = new Map((local.order || []).map((key, i) => [key, i]));
            entries.sort((a, b) => (pos.has(a.key) ? pos.get(a.key) : 1e9) - (pos.has(b.key) ? pos.get(b.key) : 1e9));
            local.order = entries.map((e) => e.key);
            // A colour per card, kept while it lives: the first not taken by another card.
            const inks = local.inks || {};
            const live = new Set(local.order);
            Object.keys(inks).forEach((key) => { if (!live.has(key)) delete inks[key]; });
            entries.forEach((e) => {
                if (inks[e.key] === undefined) {
                    const taken = new Set(Object.values(inks));
                    let c = 0;
                    while (taken.has(c) && c < GROUP_INK.length) c += 1;
                    inks[e.key] = c % GROUP_INK.length;
                }
                e.ink = GROUP_INK[inks[e.key]];
            });
            local.inks = inks;
            plan.cards = entries;
            plan.inkOf = {};
            entries.forEach((e) => { if (e.k !== null) plan.inkOf[e.k] = e.ink; });
            return plan;
        }
        function paint() {
            const before = chipsAt();
            const st = state();
            const plan = ordered(proposal(clusters, root, st));
            body.replaceChildren(h("div.sm-related-left", null, matrix(st, plan), quickRow(), legend()), groupsTable(st, plan));
            if (local.focusName && typeof body.querySelector === "function") {
                const input = body.querySelector('input[data-made="' + local.focusName + '"]');
                local.focusName = null;
                if (input) {
                    input.focus();
                    input.select();
                    if (typeof input.scrollIntoView === "function") input.scrollIntoView({ block: "nearest", behavior: "smooth" });
                }
            }
            if (!before.size || reduced() || typeof body.querySelectorAll !== "function") return;
            body.querySelectorAll("[data-chip]").forEach((el) => {
                const was = before.get(el.getAttribute("data-chip"));
                if (!was || typeof el.animate !== "function") return;
                const now = el.getBoundingClientRect();
                const dx = was.left - now.left;
                const dy = was.top - now.top;
                if (Math.abs(dx) < 2 && Math.abs(dy) < 2) return;
                el.animate([{ transform: "translate(" + dx + "px, " + dy + "px)", opacity: 0.6 },
                    { transform: "translate(0, 0)", opacity: 1 }],
                    { duration: 380, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)" });
            });
        }

        // -- the slider over the tree ------------------------------------------------------------------------
        // The slider says how many groups the cut makes (1 to every row); the cut is stored as a height (0-100).
        function cutRow() {
            const n = clusters.length;
            const value = groupsAt(root, local.opts.cut === undefined ? DEFAULT_CUT : local.opts.cut);
            const mount = h("div.sm-related-slider");
            // The typed count after "more", not between the track and it (owner, 2026-12-22): fewer —o— more  5 groups.
            const count = h("span.sm-related-count");
            const set = (v) => {
                const k = Math.min(n, Math.max(1, Math.round(Number(v) || 1)));
                if (groupsAt(root, local.opts.cut === undefined ? DEFAULT_CUT : local.opts.cut) === k) return;
                keep({ cut: cutFor(root, k) });
                paint();
            };
            const slotted = typeof window.PlexoraSlider === "function";
            if (slotted) {
                const digits = String(n).length;
                new window.PlexoraSlider(mount, { min: 1, max: n, step: 1, integer: true, value, unit: "groups",
                    fitFields: { high: digits, low: digits }, fieldsSlot: count,
                    ariaLabel: "Groups the tree is cut into", onInput: (v) => set(v), onChange: (v) => set(v) });
            } else {
                const range = h("input.sm-range", { type: "range", min: 1, max: n, step: 1, value: String(value),
                    "aria-label": "Groups the tree is cut into", oninput: (e) => set(e.target.value) });
                mount.append(range);
            }
            return h("div.sm-related-cut", null, h("span.sm-section-label", null, "Cut the tree into"),
                h("span.sm-section-note", null, "fewer"), mount, h("span.sm-section-note", null, "more"),
                slotted ? count : null, featureRow());
        }

        // -- the markers (or cell types) shown, beside the cut (owner, 2026-12-22) ------------------------------
        // Show: every one (the default) or those that set the groups apart; the list opens to pick them by hand.
        // Both ask the server again (`args.set`); a new Show starts from its own set, so a hand-picked list goes.
        function featureRow() {
            if (typeof args.set !== "function") return null;
            const control = payload.control || "related_markers";
            const items = (payload.markers || []).map(String);
            const shown = (payload.shown || []).map(String);
            const defaults = (payload.default || []).map(String);
            const pick = payload.pick === "differing" ? "differing" : "all";
            const same = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
            const seg = payload.picks && U && U.segmented ? U.segmented({ label: "Show", value: pick,
                choices: [{ value: "all", label: "All", tip: "Every " + WORDS.feature },
                    { value: "differing", label: "Differing", tip: Cap(WORDS.features) + " that set the " + WORDS.groups + " apart" }],
                onChange: (v) => args.set({ related_pick: v, [control]: null }) }).node : null;
            const total = Number(payload.all) || items.length;
            const choose = button(shown.length + " of " + total, { class: "sm-btn-sm sm-related-choose", icon: "list",
                onclick: (e) => {
                    if (!U || !U.pickList) return;
                    // A large panel: two columns and a search (owner, 2026-12-22); a few stay one column.
                    const large = items.length >= LARGE_PANEL;
                    U.pickList(e.currentTarget, { title: Cap(WORDS.features), noun: WORDS.features, items, multiple: true,
                        columns: large ? 2 : 1, search: large,
                        value: shown, onChange: (values) => args.set({ [control]: same(values.map(String), defaults) ? null : values }) });
                } });
            choose.setAttribute("aria-label", "Choose the " + WORDS.features + " shown");
            return h("div.sm-related-feats", null, h("span.sm-section-label", null, Cap(WORDS.features)), seg, choose);
        }

        // -- the tree and the matrix --------------------------------------------------------------------------
        function matrix(st, plan) {
            const TOP = 82;
            const shown = (payload.shown || []).filter((m) => (payload.markers || []).includes(m));
            const col = new Map((payload.markers || []).map((m, j) => [m, j]));
            const checked = Boolean(args.stable);
            // The id column as wide as the longest id (at most ID_CHARS), so a name never runs over it.
            const IDW = Math.max(24, Math.min(ID_CHARS, Math.max(...clusters.map((c) => c.length))) * 6.6 + 8);
            // The card's width (owner, 2026-12-16: the plot uses the full width, the tree stays compact) goes first
            // to the names, so a whole name and its "· kept apart" show, then to the matrix's columns, the text
            // staying its size. The tree keeps a small width: only its shape is read, not its length.
            const CH = 6.3;
            const merging = new Map();
            st.mergedGroups.forEach((g) => g.members.forEach((id) => merging.set(id, g.name)));
            const least = types ? (merging.size ? 18 : 12) : NAME_CHARS;
            const longest = Math.max(least, ...clusters.map((id) => {
                const rec = nameOf(id);
                const text = merging.has(id) ? "→ " + merging.get(id) : (rec && rec.name ? String(rec.name) : "");
                return text.length + 14;
            }));
            const TREE = 84;
            const fixed = 14 + 14 + IDW + 14 + 14 + (checked ? 18 : 0) + 44 + 4;
            const minName = least * CH;
            const base = TREE + fixed + minName + shown.length * 26;
            const spare = Math.max(0, Math.floor(local.width || 0) - base);
            const toNames = Math.min(spare, Math.max(0, Math.min(64, longest) * CH - minName));
            const NAMEW = minName + toNames;
            const nameChars = Math.floor(NAMEW / CH);
            const rest = spare - toNames;
            const CW = shown.length ? Math.min(90, 26 + Math.floor(rest / shown.length)) : 26;
            const TW = TREE + Math.min(60, Math.max(0, rest - (CW - 26) * shown.length));
            const RH = spare > 160 ? 20 : 16;
            const NX = TW + 14;
            const NAMEX = NX + 14 + IDW;
            const CX = NAMEX + NAMEW;
            const MX = CX + 14;
            const SX = MX + shown.length * CW + 14;
            const RX = SX + (checked ? 18 : 0) + 44;
            const W = RX + 4;
            const n = clusters.length;
            const maxH = root.h || 0;
            const X = (ht) => (maxH ? TW - (ht / maxH) * (TW - 4) : TW);
            const yOf = {};
            root.leaves.forEach((l, k) => { yOf[l] = TOP + k * RH + RH / 2; });
            const mergedName = {};
            st.mergedGroups.forEach((g) => g.members.forEach((id) => { mergedName[id] = g.name; }));
            const focusG = local.focus !== null && plan.groupOf[local.focus] !== undefined ? plan.groupOf[local.focus] : null;
            const ink = (k) => (plan.inkOf && plan.inkOf[k]) || GROUP_INK[k % GROUP_INK.length];
            const index = new Map(clusters.map((c, i) => [c, i]));
            // A cut part drawn in its group's colour when it is (part of) a proposed group.
            const partInk = plan.parts.map((p) => {
                const k = p.map((id) => plan.groupOf[id]).find((v) => v !== undefined);
                return p.length > 1 && k !== undefined ? ink(k) : null;
            });
            const partOf = {};
            plan.parts.forEach((p, k) => p.forEach((id) => { partOf[index.get(id)] = k; }));
            let s = "";
            // Row backgrounds: the focused group, merged rows greyed.
            root.leaves.forEach((l) => {
                const id = clusters[l];
                const fill = focusG !== null && plan.groupOf[id] === focusG ? "#EEF3FA" : (mergedName[id] ? "#F7F8FA" : null);
                if (fill) s += '<rect x="0" y="' + (yOf[l] - RH / 2) + '" width="' + W + '" height="' + RH + '" fill="' + fill + '"/>';
            });
            // Headers.
            shown.forEach((m, k) => {
                const x = MX + k * CW + CW / 2 + 3;
                const y = TOP - 6;
                const extra = (payload.default || []).includes(m) ? "" : " is-added";
                s += '<text class="sm-related-head' + extra + '" x="' + x + '" y="' + y + '" transform="rotate(-50 ' + x + " " + y + ')">' + esc(cut(m, 14)) + "</text>";
            });
            s += '<text class="sm-related-head is-col" x="' + NX + '" y="' + (TOP - 8) + '">' + esc(Cap(WORDS.group)) + (types ? "" : " and suggestion") + "</text>";
            if (checked) s += '<text class="sm-related-head is-col" x="' + (SX - 4) + '" y="' + (TOP - 8) + '">Stable</text>';
            s += '<text class="sm-related-head is-col" x="' + RX + '" y="' + (TOP - 8) + '" text-anchor="end">Cells</text>';
            // The tree.
            const walk = (nd) => {
                if (!nd.a) return yOf[nd.leaves[0]];
                const ya = walk(nd.a);
                const yb = walk(nd.b);
                const gc = nd.h <= plan.t ? partInk[partOf[nd.leaves[0]]] : null;
                s += '<path d="M' + X(nd.a.h) + " " + ya + "H" + X(nd.h) + "V" + yb + "H" + X(nd.b.h) + '" fill="none" stroke="' +
                    (gc || "#98A2B3") + '" stroke-width="' + (gc ? 1.6 : 1.1) + '"/>';
                return (ya + yb) / 2;
            };
            if (n > 1) walk(root);
            if (n > 1 && maxH) {
                s += '<line x1="' + X(plan.t) + '" x2="' + X(plan.t) + '" y1="' + (TOP - 2) + '" y2="' + (TOP + n * RH) +
                    '" stroke="#8A5A0B" stroke-width="1.2" stroke-dasharray="4 3"/>';
            }
            // Brackets beside the clusters already merged in Name the clusters.
            st.mergedGroups.forEach((g) => {
                const ys = g.members.map((id) => yOf[index.get(id)]).filter((y) => y !== undefined);
                if (ys.length < 2) return;
                const a = Math.min(...ys) - 6;
                const b = Math.max(...ys) + 6;
                s += '<path d="M' + (CX + 6) + " " + a + "h4V" + b + 'h-4" fill="none" stroke="#1F2937" stroke-width="1.6"><title>' +
                    esc("Merged as " + g.name + " in " + WORDS.step) + "</title></path>";
            });
            const apart = new Set((st.apart || []).map(String));
            const joined = st.joined || {};
            root.leaves.forEach((l, k) => {
                const id = clusters[l];
                const y = yOf[l] - RH / 2;
                const ty = y + RH / 2 + 4;
                const g = plan.groupOf[id];
                const rec = nameOf(id);
                const merged = mergedName[id];
                const name = merged ? "→ " + merged : (rec && rec.name ? rec.name : "");
                const ex = merged ? "" : apart.has(id) ? " · kept apart" : joined[id] !== undefined ? " · added" : "";
                s += '<g class="sm-related-row" data-cluster="' + esc(id) + '">';
                s += '<rect x="' + (TW + 4) + '" y="' + y + '" width="' + (CX - TW - 4) + '" height="' + RH + '" fill="transparent"/>';
                if (g !== undefined) s += '<rect x="' + (TW + 4) + '" y="' + y + '" width="4" height="' + RH + '" fill="' + ink(g) + '"/>';
                s += '<rect x="' + NX + '" y="' + (y + RH / 2 - 4.5) + '" width="9" height="9" rx="2" fill="' + esc(colorOf(id, k)) + '"/>';
                s += '<text class="sm-related-id" x="' + (NX + 14) + '" y="' + ty + '">' + esc(cut(id, ID_CHARS)) + "</text>";
                s += '<text class="sm-related-name' + (merged ? " is-merged" : "") + '" x="' + NAMEX + '" y="' + ty + '">' +
                    esc(cut(name, Math.max(8, nameChars - ex.length))) + (ex ? '<tspan class="sm-related-ex">' + esc(ex) + "</tspan>" : "") +
                    "<title>" + esc(id + (name ? ": " + name : "") + (rec && rec.name && !merged ? " (suggested, inferred)" : "")) + "</title></text>";
                s += "</g>";
                const i = index.get(id);
                shown.forEach((m, c) => {
                    const j = col.get(m);
                    const z = payload.z[i][j];
                    const mean = payload.means[i][j];
                    s += '<rect x="' + (MX + c * CW + 1) + '" y="' + (y + 1) + '" width="' + (CW - 2) + '" height="' + (RH - 2) +
                        '" fill="' + heat(z) + '"><title>' + esc(id + " · " + m + ": " + (kinds ? Math.round(100 * Number(mean)) + "% of its cells"
                            : "mean " + Number(mean).toFixed(2)) + ", " +
                        (z >= 0 ? "+" : "") + Number(z).toFixed(1) + " SD from the " + WORDS.groups + "' mean") + "</title></rect>";
                });
                if (checked) {
                    const stb = (args.stable || {})[id];
                    const w = stb && STABLE[stb.call];
                    const tip = w ? w[0] + (stb.stability !== null && stb.stability !== undefined
                        ? " (" + Math.round(Number(stb.stability) * 100) + "% of its sampled cells stay together)" : "")
                        : "Too few of its cells in the check's sample to say";
                    s += w ? '<circle cx="' + (SX + 6) + '" cy="' + yOf[l] + '" r="4" fill="' + w[1] + '"><title>' + esc(tip) + "</title></circle>"
                        : '<circle cx="' + (SX + 6) + '" cy="' + yOf[l] + '" r="3.5" fill="none" stroke="#B0B8C4"><title>' + esc(tip) + "</title></circle>";
                }
                s += '<text class="sm-related-cells" x="' + RX + '" y="' + ty + '" text-anchor="end">' + esc(short(cellsOf.get(id))) +
                    "<title>" + esc(exact(cellsOf.get(id)) + " cells") + "</title></text>";
            });
            const svg = h("div.sm-related-plot", { html: '<svg class="sm-related-svg" viewBox="0 0 ' + W + " " + (TOP + n * RH + 4) +
                '" width="' + W + '" role="img" aria-label="' + esc(Cap(WORDS.groups) + " ordered by a tree of their " + (kinds ? "cell-type make-up" : "mean expression") + ", with a " + WORDS.feature + " matrix") + '">' + s + "</svg>" });
            svg.addEventListener("click", (e) => {
                const row = e.target.closest && e.target.closest(".sm-related-row");
                if (!row) return;
                const id = row.getAttribute("data-cluster");
                local.focus = local.focus === id ? null : id;
                paint();
            });
            return svg;
        }

        // -- the merges made at once, right under the plot (Related cell types) ----------------------------------
        function quickRow() {
            if (!types) return null;
            const quick = quickMerges(payload, typedNames());
            const said = (g) => g.members.filter((id) => id !== g.name).join(", ") + " into " + g.name;
            const act = (label, groups) => {
                const b = button(label, { class: "sm-btn-sm", icon: "merge", onclick: () => mergeNow(groups, b) });
                b.setAttribute("data-tooltip", groups.map(said).join("; "));
                return b;
            };
            const n = quick.likely.reduce((a, g) => a + g.members.filter((id) => (payload.likely || {})[id]).length, 0);
            if (!n && !quick.parents.length) return null;
            return h("div.sm-related-quick", null, n ? act("Merge likely (" + n + ")", quick.likely) : null,
                quick.parents.length ? h("span.sm-section-label", null, "Merge into") : null,
                quick.parents.map((g) => act(g.name + " (" + g.members.length + ")", [g])));
        }

        function legend() {
            const tf = (payload.tree || {}).markers || [];
            const fromShown = payload.tree_from === "shown";
            const dots = args.stable ? ["held", "partly", "between", "loose"].map((k) => h("span.sm-related-key", null,
                h("i.sm-related-dot", { style: { background: STABLE[k][1] } }), STABLE[k][0])) : [];
            return h("div.sm-related-legend", null,
                h("span.sm-related-key", null, WORDS.scale, h("i.sm-related-ramp"), "low → high"),
                dots,
                h("span.sm-related-key", null, "Tree from " + (fromShown ? "the " + WORDS.features + " shown"
                    : payload.pick === "all" ? "all " + tf.length + " " + WORDS.features
                        : payload.pick === "differing" ? "the " + tf.length + " differing " + WORDS.features
                            : "the " + tf.length + " default " + WORDS.features)
                    + ": correlation, average linkage"),
                payload.reads ? h("span.sm-related-key", null, "Reads " + payload.reads) : null);
        }

        // -- the groups to merge, under the plot ------------------------------------------------------------------
        // Moving one row by hand (drag and drop, Add, ×, New group): kept as the same `apart` and `joined` changes.
        const moveTo = (id, anchor) => {
            const left = detached(clusters, root, state(), id);
            keep({ joined: Object.assign(left.joined, { [String(id)]: String(anchor) }), apart: left.apart });
            paint();
        };
        // Out of its group, into Not in a group: out of any group it was added to, and kept apart from the cut's.
        const takeOut = (id) => {
            id = String(id);
            const left = detached(clusters, root, state(), id);
            keep({ joined: left.joined, apart: left.apart.concat([id]) });
            paint();
        };
        // Break up a group: each of its rows on its own again, so all of them land in Not in a group; a group
        // started with New group is gone with it.
        const breakUp = (members, made) => {
            const ids = members.map(String);
            const j = Object.assign({}, local.opts.joined || {});
            const apart = (local.opts.apart || []).slice();
            ids.forEach((id) => {
                delete j[id];
                if (!apart.includes(id)) apart.push(id);
            });
            // Rows that were added to one of these follow it nowhere now.
            Object.keys(j).forEach((k) => { if (ids.includes(String(j[k])) || (made && j[k] === "@" + made)) delete j[k]; });
            const patch = { joined: j, apart };
            if (made) {
                patch.made = (local.opts.made || []).filter((m) => m !== made);
                const names = Object.assign({}, local.opts.group_names || {});
                delete names["@" + made];
                patch.group_names = names;
            }
            keep(patch);
            paint();
        };
        // New group: an empty card, its name ready to type; rows are dragged in (or dropped on New group itself).
        const newGroup = (first) => {
            const have = local.opts.made || [];
            const named = local.opts.group_names || {};
            // An id no group has used, so no name typed before (kept in group_names) comes back on it.
            const used = new Set(have.concat(Object.keys(named).filter((k) => k.charAt(0) === "@").map((k) => k.slice(1)))
                .concat(Object.values(local.opts.joined || {}).filter((v) => String(v).charAt(0) === "@").map((v) => String(v).slice(1))));
            let k = have.length + 1;
            while (used.has("g" + k)) k += 1;
            const made = "g" + k;
            const patch = { made: have.concat([made]) };
            if (first) {
                patch.joined = Object.assign({}, local.opts.joined || {}, { [String(first)]: "@" + made });
                patch.apart = (local.opts.apart || []).filter((x) => x !== String(first));
            }
            keep(patch);
            local.focusName = made;
            paint();
        };
        const dragged = (e) => (e.dataTransfer ? e.dataTransfer.getData("text/plain") : "") || local.drag || "";
        const dropZone = (onDrop) => ({
            ondragover: (e) => { e.preventDefault(); e.currentTarget.classList.add("is-drop"); },
            ondragleave: (e) => e.currentTarget.classList.remove("is-drop"),
            ondrop: (e) => {
                e.preventDefault();
                e.currentTarget.classList.remove("is-drop");
                const id = dragged(e);
                local.drag = null;
                if (id) onDrop(String(id));
            },
        });
        const chipDrag = (id) => ({ draggable: "true",
            ondragstart: (e) => { local.drag = id; if (e.dataTransfer) { e.dataTransfer.setData("text/plain", id); e.dataTransfer.effectAllowed = "move"; } },
            ondragend: () => { local.drag = null; } });

        function groupsTable(st, plan) {
            const typed = typedNames();
            const groupNames = local.opts.group_names || {};
            const mergedIds = new Set(st.merged);
            const free = root.leaves.map((l) => clusters[l]).filter((id) => !mergedIds.has(id));
            const stay = free.length - plan.groups.reduce((a, m) => a + m.length, 0);
            // The nearest type every member is a kind of, when they are several types.
            const shared = (members) => (suggestions(members, typeOf).length < 2 ? null
                : ((payload.parents || []).find((p) => members.every((id) => p.members.includes(id))) || {}).name);
            const nameFor = (members, made) => {
                if (made) {
                    const own = String(groupNames["@" + made] || "").trim();
                    return own || shared(members) || suggestions(members, typeOf)[0] || "New group";
                }
                const key = groupKey(members);
                if (groupNames[key] !== undefined && String(groupNames[key]).trim()) return String(groupNames[key]).trim();
                return shared(members) || suggestions(members, typeOf)[0] || members.map((id) => String(typed[id] || "").trim()).find(Boolean)
                    || members.join("+");
            };
            // Each proposed group as a card: its name, its rows (drag one out, or onto another card), what they are
            // suggested as and what differs most inside; Break up sends every row of it back to Not in a group.
            const card = (members, k, made, inkColour) => {
                const key = made ? "@" + made : groupKey(members);
                const sug = suggestions(members, nameOf);
                const told = members.filter((id) => suggestions([id], nameOf).length).length;
                const diff = mostDifferent(members, payload);
                const input = h("input.sm-input.sm-related-name-input", { type: "text", value: nameFor(members, made),
                    "data-made": made || null,
                    "aria-label": "Name for the group of " + members.join(", "),
                    oninput: (e) => keep({ group_names: Object.assign({}, local.opts.group_names || {}, { [key]: e.target.value }) }) });
                const tags = members.map((id) => {
                    const added = (st.joined || {})[id] !== undefined;
                    const rec = nameOf(id);
                    return h("span.sm-vfocus.sm-related-tag" + (added ? ".is-added" : ""),
                        Object.assign({ "data-tooltip": rec && rec.name ? rec.name : null, "data-chip": id }, chipDrag(id)),
                        h("i.sm-related-sw", { style: { background: colorOf(id, clusters.indexOf(id)) } }),
                        h("span.sm-vfocus-body", null, id),
                        h("button.sm-vfocus-x", { type: "button", "aria-label": "Take " + id + " out of this group",
                            "data-tooltip": "Take it out: back to Not in a group", onclick: () => takeOut(id) },
                            window.ScimapDom.icon("x", "xs")));
                });
                const addable = free.filter((id) => !members.includes(id));
                const target = made ? "@" + made : members[0];
                const add = button("Add", { class: "sm-btn-sm sm-btn-dashed sm-related-add", icon: "plus", onclick: (e) => {
                    if (!U || !U.pickList) return;
                    U.pickList(e.currentTarget, { title: "Add a " + WORDS.group, noun: WORDS.groups,
                        items: addable.map((id) => ({ value: id, label: id + (nameOf(id) && nameOf(id).name ? " · " + nameOf(id).name : "") })),
                        onChange: (v) => {
                            const id = Array.isArray(v) ? v[0] : v;
                            if (id === undefined || id === null || id === "") return;
                            moveTo(id, target);
                        } });
                } });
                add.setAttribute("data-tooltip", "Bring any " + WORDS.group + " into this group");
                const drop = h("button.sm-btn-icon.sm-related-break", { type: "button", "aria-label": "Break up this group",
                    "data-tooltip": made && members.length < 2 ? "Remove this group" : "Break up: its " + WORDS.groups + " go back to Not in a group",
                    onclick: () => breakUp(members, made) },
                    window.ScimapDom.icon("trash", "sm"));
                const cellsN = members.reduce((a, id) => a + (cellsOf.get(id) || 0), 0);
                const renamed = members.filter((id) => String(typed[id] || "").trim() && String(typed[id]).trim() !== nameFor(members, made));
                const short2 = members.length < 2;
                const sugText = short2 ? (members.length ? "Drag one more " + WORDS.group + " here to make it a group"
                    : "Drag " + WORDS.groups + " here from a group or from Not in a group")
                    : types ? "" : !sug.length ? "No suggestions" : sug.length === 1 ? (told === members.length ? "All " : told + " of " + members.length + ": ") + sug[0]
                    : sug.length + " different: " + sug.slice(0, 3).join(", ") + (sug.length > 3 ? "…" : "");
                const diffText = diff && diff.d > 0 ? diff.marker + " higher in " + diff.hi + " than " + diff.lo + " (" +
                    (kinds ? Math.round(diff.d) + " points" : diff.d.toFixed(1) + " log") + ")" : null;
                return h("div.sm-related-gcard.sm-related-drop" + (short2 ? ".is-new" : "") +
                    (local.focus !== null && plan.groupOf[local.focus] === k ? ".is-focus" : ""),
                    Object.assign({ style: { "--g-ink": inkColour || GROUP_INK[0] } },
                        dropZone((id) => { if (!members.includes(id)) moveTo(id, target); })),
                    h("div.sm-related-ghead", null, input,
                        h("span.sm-related-gcells", { "data-tooltip": exact(cellsN) + " cells" }, short(cellsN) + " cells"), drop),
                    h("div.sm-related-tags", null, tags, addable.length ? add : null),
                    !sugText && !renamed.length ? null : h("div.sm-related-gnote" + (short2 ? ".is-muted" : sug.length > 1 ? ".is-warn" : sug.length === 1 ? ".is-ok" : ".is-muted"), null, sugText,
                        renamed.map((id) => h("span.sm-related-renamed", null,
                            id + " is named " + String(typed[id]).trim() + " in " + WORDS.step))),
                    diffText ? h("div.sm-related-gnote.is-muted", { "data-tooltip": kinds
                        ? "The cell type whose share differs most between the group's neighborhoods (percentage points)"
                        : "The " + WORDS.feature + " whose mean differs most between the group's " + WORDS.groups + " (log scale)" },
                        "Most different: " + diffText) : null);
            };
            const cards = (plan.cards || []).map((e) => card(e.members, e.k, e.made, e.ink));
            const head = h("div.sm-related-ghead-all", null,
                h("span.sm-section-label", null, plan.groups.length === 1 ? "1 group to merge" : plan.groups.length + " groups to merge"),
                h("span.sm-section-note", null, stay === 1 ? "1 " + WORDS.group + " on its own" : stay + " " + WORDS.groups + " on their own"));
            const how = h("p.sm-section-note.sm-related-how", null,
                "Drag a " + WORDS.group + " between groups or to Not in a group · your changes stay when you move the cut");
            const table = cards.length ? h("div.sm-related-gcards", null, cards)
                : h("p.sm-section-note", null, "No group of two or more at this cut: move it toward fewer groups, or add " + WORDS.groups + " to one.");
            // Not in a group: every row the cut leaves alone, to drag onto a group (or drop back here to take one
            // out), and a new group started by dropping two of them on it.
            const grouped = new Set(plan.groups.flat().concat(plan.pending.flatMap((p) => p.members)));
            const loose = free.filter((id) => !grouped.has(id));
            const chip = (id) => {
                const rec = nameOf(id);
                return h("span.sm-vfocus.sm-related-tag.is-loose", Object.assign({ "data-tooltip": rec && rec.name ? rec.name : null, "data-chip": id }, chipDrag(id)),
                    h("i.sm-related-sw", { style: { background: colorOf(id, clusters.indexOf(id)) } }),
                    h("span.sm-vfocus-body", null, id + (rec && rec.name ? " · " + cut(String(rec.name), 22) : "")));
            };
            const tray = h("div.sm-related-tray.sm-related-drop", dropZone((id) => { if (grouped.has(id)) takeOut(id); }),
                h("span.sm-section-label", null, "Not in a group"),
                h("span.sm-section-note", null, loose.length ? "Drag one onto a group, or onto New group" : "Every " + WORDS.group + " is in a group"),
                h("span.sm-related-tags", null, loose.map(chip)));
            const startBtn = button("New group", { class: "sm-btn-sm sm-btn-dashed", icon: "plus", onclick: () => newGroup(null) });
            startBtn.setAttribute("data-tooltip", "An empty group to name and drag " + WORDS.groups + " into");
            const fresh = h("div.sm-related-new.sm-related-drop", dropZone((id) => newGroup(id)),
                startBtn, h("span.sm-section-note", null, "or drop a " + WORDS.group + " here to start one with it"));
            const said = changes(st, nameOf);
            const changed = said.length ? h("div.sm-related-line", null, h("span.sm-section-label", null, "Your changes to the cut"),
                said.map((x) => h("span", null, x.text + " ", h("button.sm-btn-link", { type: "button", onclick: () => {
                    if (x.kind === "apart") keep({ apart: (local.opts.apart || []).filter((v) => v !== x.id) });
                    else {
                        const j = Object.assign({}, local.opts.joined || {});
                        delete j[x.id];
                        keep({ joined: j });
                    }
                    paint();
                } }, "Undo")))) : null;
            const n = plan.groups.length;
            const go = button(n ? "Merge " + n + (n === 1 ? " group" : " groups") : "Nothing to merge", { kind: "primary",
                class: "sm-related-merge", disabled: !n,
                onclick: () => mergeNow(plan.groups.map((m, k) => ({ name: nameFor(m, plan.madeOf[k]), members: m.slice(),
                    made: plan.madeOf[k] })), go) });
            go.setAttribute("data-tooltip", "Updates " + WORDS.step + " with these names and runs it: a new column with the "
                + "groups merged. " + column + " stays as it is.");
            const merged = st.mergedGroups.length ? h("div.sm-related-line", null, h("span.sm-section-label", null, "Merged"),
                st.mergedGroups.map((g) => h("span", null, h("b", null, g.name), " ", h("span.sm-muted", null, "← " + g.members.join(", ")), " ",
                    h("button.sm-btn-link", { type: "button", onclick: (e) => undoNow(g.members, e.currentTarget) }, "Undo")))) : null;
            return h("div.sm-stack.sm-related-groups", null, head, how, table, fresh, tray, changed,
                h("div.sm-related-actions", null, go, h("span.sm-section-note", null,
                    "A merge gives " + WORDS.groups + " one name, saved in " + WORDS.step + ". Nothing is " + (WORDS.group === "cluster" ? "reclustered" : "recomputed")
                    + ", and every merge can be undone.")),
                merged);
        }

        // -- merging is naming ------------------------------------------------------------------------------------
        async function save(names, busy) {
            if (busy) busy.disabled = true;
            try {
                const step = nameStep();
                if (step) {
                    ctx.setParams(step.id, { names }, true);
                    if (ctx.run) await ctx.run(step.id);
                } else if (ctx.op) {
                    const op = { op: "add_cell", tool: "name_groups", params: { source: column, names }, after: cell.id, offer: true };
                    if (cell.data_id && cell.data_id !== "main") op.data_id = cell.data_id;
                    const answer = await ctx.op(op);
                    const id = answer && answer.created && answer.created[0];
                    if (id && ctx.run) await ctx.run(id);
                }
            } finally {
                if (busy) busy.disabled = false;
                paint();
            }
        }

        function mergeNow(groups, busy) {
            if (!groups.length) return;
            const out = mergeNames(typedNames(), local.opts.prior || {}, groups);
            const done = new Set(groups.flatMap((g) => g.members));
            // The changes that made these groups are spent: what is merged is in Name the clusters now.
            const joined = Object.assign({}, local.opts.joined || {});
            Object.keys(joined).forEach((k) => { if (done.has(k)) delete joined[k]; });
            const spent = new Set(groups.map((g) => g.made).filter(Boolean));
            keep({ prior: out.prior, joined, apart: (local.opts.apart || []).filter((x) => !done.has(x)),
                made: (local.opts.made || []).filter((m) => !spent.has(m)) });
            const step = nameStep();
            if (step) step.params = Object.assign({}, step.params, { names: out.names });
            return save(out.names, busy);
        }

        function undoNow(members, busy) {
            const out = undoNames(typedNames(), local.opts.prior || {}, members);
            keep({ prior: out.prior });
            const step = nameStep();
            if (step) step.params = Object.assign({}, step.params, { names: out.names });
            return save(out.names, busy);
        }

        node.append(cutRow(), body);
        paint();
        // Re-fit the plot when the card's width changes (the first time it is on the page, a resize).
        if (typeof window.ResizeObserver === "function") {
            let timer = null;
            const fit = new window.ResizeObserver((entries) => {
                const w = Math.round(entries[0].contentRect.width);
                if (!w || Math.abs(w - (local.width || 0)) < 8) return;
                clearTimeout(timer);
                timer = setTimeout(() => { local.width = w; paint(); }, local.width ? 120 : 0);
            });
            fit.observe(node);
        }
        return node;
    }

    return { render, model: { tree, cutAt, groupsAt, cutFor, proposal, detached, groupKey, mergedGroups, quickMerges, mergeNames, undoNames, changes, DEFAULT_CUT } };
})();

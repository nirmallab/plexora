// The conversation as the notebook shows it: no DOM, no requests.
//
// The transcript is a list of events (server/assistant.py). `reduce` folds
// them into turns: one message from the person, what was said and done about
// it, and the steps it added. `placed` says where each part stands between
// the notebook's steps: the message after the step it was asked at, a
// sentence after the last step made before it was said, and above the step
// it led to wherever that step stands. Both are plain
// functions of their arguments, so the page can be drawn again from the
// events alone, and tests drive them with node.
window.ScimapTalk = (function () {
    "use strict";

    // What the assistant did without making a step, in the past tense: the folded line's words.
    const WORDS = {
        scimap_read_notebook: "read the notebook",
        scimap_check_panel: "checked which cells the markers can name",
        scimap_find_tool: "searched the analyses",
        scimap_describe_tool: "read an analysis's settings",
        scimap_look_at_plot: "looked at a plot",
        scimap_show_cells: "looked at cells on the tissue",
        scimap_change_step: "changed a step",
        scimap_draw_rois: "kept the outlines as ROIs",
        scimap_edit_data: "changed the data by hand",
        scimap_save_file: "saved a file",
        scimap_read_questions: "read the questions",
        scimap_record_question: "wrote to Questions",
        scimap_search_papers: "searched for papers",
        scimap_look_up_marker: "looked up a marker",
        scimap_read_source: "read a source",
        run_program: "ran a script",
        read_skill: "read a guide",
        list_skills: "read a guide",
        spawn_agents: "worked on parts side by side",
        render_region: "looked at the tissue",
        inspect_project: "read the image's details",
        list_channels: "read the channels",
        get_all_gates: "read the gates",
        list_rois: "read the ROIs",
        get_qc_results: "read the quality checks",
        scimap_ask_person: "left you a task in For you",
        "computer.environments": "looked at this computer",
        "computer.run_command": "ran a command",
        "computer.jobs": "looked at a running command",
        "computer.command_output": "looked at a running command",
        "computer.stop_command": "stopped a command",
        "computer.read_file": "read a file",
        "computer.list_files": "looked through files",
        "computer.search_files": "looked through files",
        "computer.write_file": "wrote a file",
        "computer.edit_file": "changed a file",
    };
    /** What a call on this computer does, as it is: the command itself, or the file. Null for any other call. */
    function onComputer(tool, args) {
        if (!String(tool || "").startsWith("computer.")) return null;
        const a = args || {};
        const what = String(a.command || a.path || "");
        const title = { "computer.run_command": "Run this command?", "computer.write_file": "Write this file?",
            "computer.edit_file": "Change this file?", "computer.read_file": "Read this file?" }[tool] || "Allow this?";
        return { title, what, says: String(a.description || "") };
    }
    // The step (or the file) is what these show; bookkeeping shows nothing.
    const MAKES_STEP = new Set(["scimap_analyze", "scimap_gate", "scimap_test_question", "scimap_save_file"]);
    const SILENT = new Set(["load_tool", "call_tool", "server_info", "todo", "update_checklist"]);

    function words(name) {
        return WORDS[name] || String(name || "").replace(/^(scimap|scimappro|plexora)_/, "").replace(/_/g, " ");
    }

    // The line an answer ends with ("[next] ..."): the message box's suggestion. The server takes it out of a finished
    // answer; while the answer is being written the page leaves it out, from its first bracket on.
    function unsaid(text) {
        return text.replace(/\[src_[^\]]*$/, "").replace(/(^|\n)[ \t>*_`-]*\[(n(e(x(t(\][\s\S]*)?)?)?)?)?$/i, "");
    }

    /** A file's size in words. */
    function size(bytes) {
        const n = Number(bytes) || 0;
        if (n < 1e6) return Math.max(1, Math.round(n / 1e3)) + " KB";
        return n < 1e9 ? Math.round(n / 1e6) + " MB" : (n / 1e9).toFixed(1) + " GB";
    }

    function blank() {
        return { turns: [], seq: 0 };
    }

    /** `state` with `events` added, in place. */
    function reduce(state, events) {
        (events || []).forEach((e) => {
            if (e.seq !== undefined) {
                if (e.seq <= state.seq) return;
                state.seq = e.seq;
            }
            one(state, e);
        });
        return state;
    }

    /** The answer ended without an end: Plexora was closed, or stopped, while it worked. Said, so it can go on. */
    function cut(state) {
        const turn = state.turns[state.turns.length - 1];
        if (!turn || turn.state !== "running" || turn.items.some((i) => i.kind === "approval" && i.status === "pending")) return false;
        turn.state = "stopped";
        turn.doing = null;
        turn.retrying = null;
        turn.items.forEach((i) => {
            if (i.kind === "live") i.open = false;
            if (i.kind === "work") i.calls = i.calls.filter((c) => c.ok !== null);
        });
        turn.items = turn.items.filter((i) => i.kind !== "work" || i.calls.length);
        turn.items.push({ kind: "cut", id: turn.n + ".cut", after: turn.last });
        return true;
    }

    function one(state, e) {
        const turn = state.turns[state.turns.length - 1];
        if (e.event === "anchor") {
            state.turns.push({ n: e.turn, after: e.after || null, about: e.about || null, origin: e.origin || null, said: e.said || null, text: "",
                at: e.at || null, state: "running", items: [], cells: [], made: [], last: null, decided: null });
            return;
        }
        if (!turn) return;
        // The service did not answer and is asked again: said for as long as nothing else has happened.
        turn.retrying = e.event === "retrying" ? { until: (e.at || Date.now() / 1000) + (e.wait_s || 0) } : null;
        const last = turn.items[turn.items.length - 1];
        const add = (item) => {
            item.after = turn.last;
            item.made = turn.made.length;
            item.id = turn.n + "." + turn.items.length;
            turn.items.push(item);
            return item;
        };
        switch (e.event) {
        case "user_message":
            turn.text = e.text || "";
            break;
        case "text_delta":
            if (e.agent) break;
            if (!(last && last.kind === "text" && last.live)) turn.revising = null;
            if (last && last.kind === "text" && last.live) {
                last.raw += e.text || "";
                last.text = unsaid(last.raw);
            } else add({ kind: "text", raw: e.text || "", text: unsaid(e.text || ""), live: true });
            break;
        case "text":
            if (e.agent) break;
            turn.next = e.next || null;
            // With a suggestion beside it, a closing question is an offer to take up, not something it waits for.
            turn.asks = !turn.next && /\?\s*$/.test(e.text || "");
            if (!String(e.text || "").trim()) {
                if (last && last.kind === "text" && last.live) turn.items.pop();
                break;
            }
            if (last && last.kind === "text" && last.live) { last.text = e.text; last.live = false; }
            else { turn.revising = null; add({ kind: "text", text: e.text, live: false }); }
            break;
        case "revising": {
            // The answer did not hold to its steps and is written again: the first one is set aside, never shown as final.
            if (e.agent) break;
            const first = [...turn.items].reverse().find((i) => i.kind === "text" && !i.aside);
            if (first) { first.live = false; first.aside = { why: "" }; }
            turn.revising = { why: "" };
            break;
        }
        case "set_aside": {
            const first = [...turn.items].reverse().find((i) => i.kind === "text" && i.aside);
            if (first) { first.aside.why = e.why || ""; first.aside.doubts = (e.doubts || []).slice(); }
            // Sent back by a second reading: nothing in it was shown to be wrong, and it stands while the checks run.
            if (first && e.by === "review") { first.aside.reading = true; first.aside.checking = e.checking || ""; }
            if (turn.revising) turn.revising.why = e.why || "";
            break;
        }
        case "checking":
            // A second reading of the answer runs (or ended): the status line says so while it does.
            turn.reading = Boolean(e.on);
            break;
        case "done":
            // The answer the turn ends on is written: what stood in for it gives way.
            if (!e.agent) turn.answered = true;
            break;
        case "task":
            // A task left for the person: shown where it was left, as well as under For you.
            if (turn.items.some((i) => i.kind === "task" && i.task === e.task)) break;
            // The card says it: the folded line about leaving it does not too.
            {
                const call = turn.items.flatMap((i) => i.kind === "work" ? i.calls : []).reverse()
                    .find((c) => c.tool === "scimap_ask_person" && c.ok !== false && !c.held);
                if (call) call.held = "task";
            }
            add({ kind: "task", task: e.task });
            break;
        case "note":
            // What was found and what comes next, written by the server: left out where the model said it itself.
            if (last && last.kind === "text" && last.after === turn.last) break;
            if (String(e.text || "").trim()) add({ kind: "say", text: e.text });
            break;
        case "cites": {
            const said = [...turn.items].reverse().find((i) => i.kind === "text");
            if (said) { said.cites = Object.assign({}, e.steps); said.look = e.look_again || null; }
            break;
        }
        case "tested": {
            // How each tested step behind the answer was tested, written by the server's code (howtested.py).
            const said = [...turn.items].reverse().find((i) => i.kind === "text");
            if (said) said.tested = Object.assign({}, e.steps);
            break;
        }
        case "sources": {
            // The papers and pages the answer cites, by id, and the ones it names that no search returned.
            const said = [...turn.items].reverse().find((i) => i.kind === "text");
            if (said) { said.sources = Object.assign({}, e.sources); said.unfounded = (e.unfounded || []).slice(); }
            break;
        }
        case "checks": {
            // What each sentence of the answer is (observed, tested, a reading), and what its steps do not hold.
            const said = [...turn.items].reverse().find((i) => i.kind === "text");
            if (said) said.checks = { sentences: e.sentences || [], doubts: e.doubts || [] };
            break;
        }
        case "tool_call": {
            if (SILENT.has(e.tool)) break;
            const call = { id: e.tool_use_id, tool: e.tool, purpose: (e.arguments || {}).purpose || null, ok: null, why: null,
                on: onComputer(e.tool, e.arguments),
                step: MAKES_STEP.has(e.tool) };
            if (last && last.kind === "work" && last.after === turn.last) last.calls.push(call);
            else add({ kind: "work", calls: [call] });
            break;
        }
        case "refused": {
            // What the server says of a call it refused, for the person: the call's own answer is written for the model.
            const call = turn.items.flatMap((i) => i.kind === "work" ? i.calls : []).reverse().find((c) => c.tool === e.tool && c.ok === null);
            if (call) call.said = { what: e.what || null, text: e.text || null };
            break;
        }
        case "tool_result":
            turn.items.forEach((i) => i.kind === "work" && i.calls.forEach((c) => {
                if (c.id !== e.tool_use_id) return;
                c.ok = e.ok !== false;
                // Read for what held the call back (`held`), never shown: it is the model's copy.
                c.why = e.ok === false ? String(e.message || (e.error && (e.error.message || e.error)) || e.summary || "") : null;
                // Left out by the person, or kept for the plan: not a failure, and said where it was decided.
                c.held = c.why ? (/^The user declined/.test(c.why) ? "declined" : /^Plan mode:/.test(c.why) ? "plan" : null) : null;
            }));
            break;
        case "step":
            if (e.stage === "reused") {
                // A step that was there and says the same: read, not made. It is no part of what the turn added.
                const used = last && last.kind === "used" ? last : add({ kind: "used", cells: [] });
                if (!used.cells.includes(e.cell_id)) used.cells.push(e.cell_id);
                break;
            }
            if (e.stage === "refused") {
                // It never ran and is off the page.
                turn.cells = turn.cells.filter((c) => c !== e.cell_id);
                turn.last = turn.cells[turn.cells.length - 1] || null;
                turn.doing = null;
                break;
            }
            if (!turn.cells.includes(e.cell_id)) turn.cells.push(e.cell_id);
            if (!turn.made.includes(e.cell_id)) turn.made.push(e.cell_id);
            turn.last = e.cell_id;
            turn.doing = e.stage === "started" ? e.cell_id : null;
            break;
        case "show":
            // An earlier step was brought back or its plots changed: the exchange stands beside it.
            turn.shown = e.cell_id;
            turn.sent = Boolean(e.asked);
            break;
        case "file":
            // Saved for the person: its Download button stands where it was made.
            add({ kind: "file", name: e.name, size: e.size || 0, figure: e.figure || null });
            break;
        case "viewer":
            // The image viewer's cells were colored for the person: the button that opens it so.
            add({ kind: "viewer", title: e.title || "", cell: e.cell_id || null, asked: e.asked || {} });
            break;
        case "live": {
            // Gates being set on the images: watched under the step for as long as it goes on.
            const open = [...turn.items].reverse().find((i) => i.kind === "live" && i.cell === e.cell_id && i.open);
            if (e.stage !== "started") { if (open) open.open = false; }
            else if (open) open.projects = e.projects || [];
            else add({ kind: "live", cell: e.cell_id, projects: e.projects || [], open: true });
            break;
        }
        case "approval_requested": {
            // Not done yet: the card asks, and the line about it waits for the answer.
            const waits = turn.items.flatMap((i) => i.kind === "work" ? i.calls : []).reverse().find((c) => c.tool === e.tool && c.ok === null);
            if (waits) waits.held = "asked";
            add({ kind: "approval", approval: e.approval_id, tool: e.tool, purpose: e.purpose || "", args: e.arguments || {}, asks: e.asks || null, status: "pending" });
            break;
        }
        case "approval_decided":
            turn.items.forEach((i) => i.kind === "work" && i.calls.forEach((c) => { if (c.held === "asked") c.held = null; }));
            turn.items.forEach((i) => { if (i.kind === "approval" && i.approval === e.approval_id) i.status = e.status; });
            break;
        case "paused":
            turn.state = "paused";
            add({ kind: "paused", reason: e.reason || null, why: e.why || null, text: e.message || "" });
            break;
        case "stopped":
            turn.state = "stopped";
            turn.reading = false;
            add({ kind: "note", text: "Stopped." });
            break;
        case "error":
            turn.state = "failed";
            add({ kind: "error", code: e.code || null, text: e.message || "It could not answer." });
            break;
        case "limit": {
            const t = state.turns.find((x) => x.n === e.turn) || turn;
            t.items.push({ kind: "limit", id: t.n + "." + t.items.length, after: t.last, text: e.reached });
            break;
        }
        case "decided": {
            const t = state.turns.find((x) => x.n === e.turn);
            if (t) t.decided = e.keep ? "kept" : "discarded";
            break;
        }
        case "turn_finished":
            turn.doing = null;
            turn.reading = false;
            turn.ended = e.at || null;
            turn.items.forEach((i) => { if (i.live) i.live = false; if (i.kind === "live") i.open = false; });
            if (turn.state === "running") turn.state = "done";
            break;
        default:
        }
    }

    /**
     * The conversation's parts in reading order, each with the step it stands
     * after (null: before the first step). A step that is gone hands its place
     * to the part before it, so removing a step never loses what was said.
     * The notebook's order is not the order things happened in (a step can be
     * put between earlier ones), so a message, and a sentence that led to a
     * step, stand above that step and never under it.
     */
    function placed(state, cellIds) {
        const have = new Set(cellIds);
        const index = new Map(cellIds.map((id, i) => [id, i]));
        // `at`, or the step before `cell` where `cell` stands at or before `at`.
        const above = (at, cell) => {
            if (at === null || !have.has(cell) || index.get(at) < index.get(cell)) return at;
            return index.get(cell) ? cellIds[index.get(cell) - 1] : null;
        };
        const out = [];
        let at = null;
        state.turns.forEach((turn, k) => {
            const home = turn.shown && !turn.cells.length && have.has(turn.shown) ? turn.shown : turn.after;
            if (home && have.has(home)) at = home;
            const cells = turn.cells.filter((c) => have.has(c));
            at = above(at, cellIds.find((id) => cells.includes(id)));
            const push = (kind, item, key, more) => out.push(Object.assign({ kind, item, turn, key: turn.n + ":" + key, after: at,
                last: k === state.turns.length - 1 }, more));
            push("asked", null, "asked");
            // Every answer set aside, as one line where the last of them stood.
            const drafts = turn.items.filter((i) => i.kind === "text" && i.aside);
            turn.items.forEach((item) => {
                if (item.after && have.has(item.after)) at = item.after;
                // The step made next, when it was put before where this was said.
                at = above(at, item.made === undefined ? null : turn.made.slice(item.made).find((c) => cells.includes(c)));
                if (item.kind === "work" && !workWords(item)) return;
                if (item.kind === "live" && !item.open) return;
                if (item.aside && item !== drafts[drafts.length - 1]) return;
                push(item.kind, item, item.id, item.aside ? { drafts } : null);
            });
            // What it adds still running: a step stands after everything said before it, so nothing follows here.
            if (cells.length) at = have.has(turn.last) ? turn.last : lastOf(cells, cellIds) || at;
            if (turn.state !== "running") push("end", null, "end");
            if (home && home === turn.shown && !turn.cells.length) beside(out, turn, home, cellIds);
        });
        return out;
    }

    /** The exchange about step `home` stands right under it: before the words that lead on to the next step. */
    function beside(out, turn, home, order) {
        const from = out.findIndex((p) => p.turn === turn);
        const next = order.slice(order.indexOf(home) + 1);
        let to = -1;
        out.slice(0, from).forEach((p, i) => {
            if ((p.kind === "say" || p.kind === "text") && p.after === home && next.length && p.turn.cells.some((c) => next.includes(c))
                && p.item !== [...p.turn.items].reverse().find((x) => x.kind === "text")) to = i;
        });
        if (to >= 0) out.splice(to, 0, ...out.splice(from));
    }

    function lastOf(cells, order) {
        let best = null;
        order.forEach((id) => { if (cells.includes(id)) best = id; });
        return best;
    }

    /** The folded line of a stretch of work: "Read the notebook, looked at a plot"; "" when every call made a step. */
    function workWords(item) {
        const said = [];
        item.calls.forEach((c) => {
            if (c.held || (c.step && c.ok !== false)) return;
            const w = !c.step ? words(c.tool) : c.tool === "scimap_save_file" ? "a file was not saved" : "an analysis did not run";
            if (!said.includes(w)) said.push(w);
        });
        if (!said.length) return "";
        const line = said.slice(0, 3).join(", ") + (said.length > 3 ? " and more" : "");
        return line.charAt(0).toUpperCase() + line.slice(1);
    }

    /** One call of a folded stretch of work, in a line for the person: what it was, and for one that was refused what
     *  the server said of it in plain words. Never the call's own answer, which is written for the model. */
    function callLine(c) {
        const did = c.purpose || words(c.tool);
        if (c.ok !== false) return did;
        const said = c.said || {};
        const what = said.what || (c.step ? (c.tool === "scimap_save_file" ? "A file" : "An analysis") : did.charAt(0).toUpperCase() + did.slice(1));
        if (said.text) return what + ": " + said.text;
        return what + (!c.step && !said.what ? ": it did not work." : c.tool === "scimap_save_file" ? " was not saved." : " did not run.");
    }

    /** Whether a turn ends in a plan to agree to: work was held back for it, or its answer lists steps in order. */
    function plans(turn) {
        if (!turn || turn.state !== "done" || turn.cells.length) return false;
        const said = [...turn.items].reverse().find((i) => i.kind === "text");
        return Boolean(said) && (turn.items.some((i) => i.kind === "work" && i.calls.some((c) => c.held === "plan"))
            || blocks(said.text).some((b) => b.kind === "ol" && b.items.length > 1));
    }

    /** The words a turn ended on: the text a summary cell is made of, when the server kept one (summaries.py). */
    function closing(turn) {
        return (turn && [...turn.items].reverse().find((i) => i.kind === "text" && !i.aside)) || null;
    }

    /**
     * Whether a draft a second reading sent back stands as the answer: it is the last one written, and no answer has
     * come after it. So it stays on the page while its checks run, and after Stop.
     */
    function stands(turn, item) {
        const drafts = turn.items.filter((i) => i.kind === "text" && i.aside);
        return Boolean(item && item.aside && item.aside.reading && !turn.answered && item === drafts[drafts.length - 1]);
    }

    /** The line under an answer that stands while it is checked, in the reader's own words. */
    function checking(item) {
        const said = String(((item || {}).aside || {}).checking || "").replace(/\s+/g, " ").trim().replace(/[.!?]+$/, "");
        return said ? "Checking: " + said + "." : "Checking this answer.";
    }

    /**
     * Whether a part said after a check step tells of the checks: what was found and what comes next, work that made
     * no step, a step used again. It folds away with them. An answer, a draft, a card or a message never does.
     */
    function narrates(p) {
        if (p.kind === "say" || p.kind === "work" || p.kind === "used") return true;
        return p.kind === "text" && !p.item.aside && !p.item.live && p.item !== closing(p.turn);
    }

    /** A summary in one line: its first sentence, plain. */
    function lead(text) {
        const first = blocks(text).map((b) => b.kind === "p" ? b.parts : b.items ? b.items[0] : null).find(Boolean) || [];
        const said = first.filter((p) => p.t !== "step" && p.t !== "src").map((p) => p.s).join("").replace(/\s+([.,;:])/g, "$1").replace(/\s+/g, " ").trim();
        return (/^.+?[.!?](?=\s+[A-Z0-9]|$)/.exec(said) || [said])[0];
    }

    /** Runs of steps made as checks (`by.role`), which the page folds: `[{key, cells}]`. A step an analysis reads
     *  (`by.input`: a measure, a column of places) checks nothing and stands by itself. */
    function checks(cells) {
        const out = [];
        let run = null;
        (cells || []).forEach((c) => {
            const by = c.by || {};
            if (by.kind === "assistant" && by.role === "check" && !by.input) {
                if (!run) { run = { key: c.id, cells: [] }; out.push(run); }
                run.cells.push(c.id);
            } else run = null;
        });
        return out;
    }

    // -- its words, as nodes ----------------------------------------------------------------
    //
    // The answer's markdown: paragraphs, lists, bold, italic, code and tables, as a small tree the page turns
    // into nodes. Never HTML: what a model writes is text.

    function blocks(text) {
        const lines = String(text || "").replace(/\r/g, "").split("\n");
        const out = [];
        let i = 0;
        const list = (re, kind) => {
            const items = [];
            while (i < lines.length && re.test(lines[i])) {
                let item = lines[i].replace(re, "");
                i += 1;
                while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !re.test(lines[i])) { item += " " + lines[i].trim(); i += 1; }
                items.push(inline(item));
            }
            out.push({ kind, items });
        };
        while (i < lines.length) {
            const line = lines[i];
            if (!line.trim()) { i += 1; continue; }
            if (/^\s*[-*•]\s+/.test(line)) { list(/^\s*[-*•]\s+/, "ul"); continue; }
            if (/^\s*\d+[.)]\s+/.test(line)) { list(/^\s*\d+[.)]\s+/, "ol"); continue; }
            if (/^#{1,4}\s+/.test(line)) { out.push({ kind: "h", parts: inline(line.replace(/^#{1,4}\s+/, "")) }); i += 1; continue; }
            if (/^\s*```/.test(line)) {
                const code = [];
                i += 1;
                while (i < lines.length && !/^\s*```/.test(lines[i])) { code.push(lines[i]); i += 1; }
                i += 1;
                out.push({ kind: "pre", text: code.join("\n") });
                continue;
            }
            if (/^\s*\|.*\|\s*$/.test(line) && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1] || "")) {
                const cut = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim()));
                const head = cut(line);
                const rows = [];
                i += 2;
                while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) { rows.push(cut(lines[i])); i += 1; }
                out.push({ kind: "table", head, rows });
                continue;
            }
            const para = [];
            while (i < lines.length && lines[i].trim() && !/^\s*([-*•]|\d+[.)])\s+|^#{1,4}\s+|^\s*```/.test(lines[i])) {
                if (para.length && /^\s*\|.*\|\s*$/.test(lines[i])) break;
                para.push(lines[i].trim());
                i += 1;
            }
            out.push({ kind: "p", parts: inline(para.join(" ")) });
        }
        return out;
    }

    /** `[{t: "text"|"b"|"i"|"code"|"step"|"src", s}]`; a citation is one part per step number or source id. */
    function inline(text) {
        const out = [];
        const re = /\*\*([^*]+)\*\*|`([^`]+)`|\[steps?\s+([\d,\s\u2013and-]+)\]|(?<![\w*])\*([^*\s][^*]*)\*(?![\w*])|\[((?:src_[0-9a-f]+[,;\s]*(?:and\s+)?)+)\]/gi;
        let from = 0;
        let m;
        while ((m = re.exec(text))) {
            if (m.index > from) out.push({ t: "text", s: text.slice(from, m.index) });
            if (m[1] !== undefined) out.push({ t: "b", s: m[1] });
            else if (m[2] !== undefined) out.push({ t: "code", s: m[2] });
            else if (m[3] !== undefined) (m[3].match(/\d+/g) || []).forEach((k) => out.push({ t: "step", s: k }));
            else if (m[5] !== undefined) (m[5].match(/src_[0-9a-f]+/gi) || []).forEach((k) => out.push({ t: "src", s: k }));
            else out.push({ t: "i", s: m[4] });
            from = m.index + m[0].length;
        }
        if (from < text.length) out.push({ t: "text", s: text.slice(from) });
        return out;
    }

    const KINDS = { observed: "Observed", tested: "Tested", reading: "Reading", assumed: "Assumed", known: "Known" };
    const plain = (text) => String(text || "").replace(/\[(?:steps?|src)[^\]]*\]/gi, "").replace(/[*`_]/g, "").replace(/\s+/g, " ").trim();

    const bare = (text) => plain(text).replace(/[\u2018\u2019]/g, "'").replace(/[\u201c\u201d]/g, '"').toLowerCase();

    /** A note cut short by the server, ended at its last whole sentence (or word). */
    function whole(text) {
        const said = String(text || "").replace(/\s+/g, " ").trim();
        if (!said || /[.!?)\]"'\u201d\u2019\u2026]$/.test(said)) return said;
        const ends = /^.*[.!?](?=\s)/.exec(said);
        return ends ? ends[0] : said.replace(/\s+\S*$/, "") + "\u2026";
    }

    // A full stop after these ends no sentence.
    const SHORTENED = /(?:\b(?:e\.g|i\.e|vs|etc|cf|approx|Fig|al)|\b[A-Z])\.$/;

    /** The first sentences of a long note, at most `most` characters; null when all of it fits. */
    function brief(text, most) {
        if (text.length <= most) return null;
        let end = 0;
        const re = /[.!?](?=\s)/g;
        let m;
        while ((m = re.exec(text)) && m.index < most) if (!SHORTENED.test(text.slice(0, m.index + 1))) end = m.index + 1;
        return end >= 40 ? text.slice(0, end) : text.slice(0, most).replace(/\s+\S*$/, "") + "\u2026";
    }

    /**
     * What is doubted in the answer as it stands, for the page: `[{settled, why, short, quote}]` (`short`: its first
     * sentences, when it is long). A point made about words that are no longer in the answer (an earlier draft's) is
     * left out; one that quotes nothing stays. A number that its steps do not show is said as a sentence.
     */
    function doubts(item) {
        const answer = bare(item && item.text);
        return (((item || {}).checks || {}).doubts || []).filter((d) => {
            const parts = bare(d.text).split(/\s*(?:\.{3}|\u2026)\s*/).filter((part) => part.length > 2);
            return parts.every((part) => answer.includes(part));
        }).map((d) => {
            let why = whole(d.why);
            const steps = d.steps || [];
            if (d.rule === "number" && d.says && steps.length) {
                const few = steps.length > 1;
                why = "The answer says " + d.says + "; " + (few ? "steps " : "step ") + list(steps) + (few ? " do" : " does") + " not show that number."
                    + (d.other ? " Step " + d.other.number + (d.other.name ? " (" + d.other.name + ")" : "") + " does." : "");
            }
            return { settled: d.outcome !== "unresolved", why, short: brief(why, 170), quote: String(d.text || "") };
        }).filter((d) => d.why);
    }

    const list = (all) => (all.length > 1 ? all.slice(0, -1).join(", ") + " and " + all[all.length - 1] : String(all[0]));

    /**
     * A reader of an answer's checked sentences, for drawing it in order: `at(cell)` is the kind of the next sentence
     * that stands on that step, said once per sentence; `cut(text)` splits a stretch of text after each sentence that
     * stands on no step but is a reading, an assumption or known: `[text, kind | null, text, ...]`.
     */
    function statements(checked) {
        const rows = ((checked || {}).sentences || []).map((s) => ({ kind: KINDS[s.kind] || null, steps: s.steps || [], tail: plain(s.text).slice(-22), said: false }));
        return {
            at(cell) {
                const row = rows.find((r) => r.steps.includes(cell) && !r.said);
                if (!row) return null;
                row.said = true;
                return row.kind;
            },
            cut(text) {
                const out = [];
                let rest = text;
                rows.forEach((r) => {
                    if (r.said || r.steps.length || !["Reading", "Assumed", "Known"].includes(r.kind) || r.tail.length < 8) return;
                    const i = rest.indexOf(r.tail);
                    if (i < 0) return;
                    r.said = true;
                    out.push(rest.slice(0, i + r.tail.length), r.kind);
                    rest = rest.slice(i + r.tail.length);
                });
                out.push(rest);
                return out;
            },
        };
    }

    return { blank, reduce, size, onComputer, cut, placed, closing, stands, checking, narrates, lead, plans, checks, words, workWords, callLine, blocks, inline, statements, doubts };
})();

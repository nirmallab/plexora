// For you (server/tasks.py): what only the person can do. A page under the study's home,
// a card on the home, and a chip on the message box that counts them and opens the page.
window.ScimapTasks = (function () {
    "use strict";
    const { h, icon, button } = window.ScimapDom;
    const API = window.ScimapApi;
    const Study = window.ScimapStudy;
    const ICONS = { look: "image", info: "help", experiment: "flask", approve: "shield", choose: "help" };
    const LOOKED = "scimap.task.looked.";

    const many = (n, one, more) => n + " " + (n === 1 ? one : more || one + "s");
    const waits = (t) => (t.waiting ? many(t.waiting, "question") + " " + (t.waiting === 1 ? "waits" : "wait") : null);
    const looked = (id) => { try { return window.localStorage.getItem(LOOKED + id) === "1"; } catch (err) { return false; } };

    /** The tasks, read with the home and after each answer. */
    async function read(home) {
        try {
            home.tasks = (await API.tasks(home.id)).tasks;
        } catch (err) {
            home.tasks = { open: [], done: [], done_count: 0 };
        }
        paintChip(home.ws, home.tasks.open.length);
        return home.tasks;
    }

    async function say(home, body) {
        if (home.busy) return;
        home.busy = body.task || body.approval;
        home.views.paint();
        try {
            home.tasks = (await API.sayTask(home.id, body)).tasks;
            paintChip(home.ws, home.tasks.open.length);
        } catch (err) { home.ws.refusal(err); }
        home.busy = null;
        home.views.paint();
        if (home.ws.assistant && home.ws.assistant.run) home.ws.assistant.run.read();
    }

    // -- one task ------------------------------------------------------------------------

    /** What answers a task: its buttons or choices, on the For you page and in the conversation. */
    function controls(home, t) {
        const off = home.busy === t.id || home.busy === t.task;
        const answer = (value) => say(home, { task: t.id, do: "answer", value });
        const cant = t.cant ? button(t.cant, { kind: t.kind === "experiment" ? "quiet" : null, disabled: off, onclick: () => say(home, { task: t.id, do: "cant" }) }) : null;
        let act = null;
        if (t.kind === "approve") {
            act = h("div.sm-as-actions", null,
                button("Approve", { kind: "primary", disabled: off, onclick: () => say(home, { conversation: t.conversation, approval: t.id, decision: "approve" }) }),
                button("Deny", { disabled: off, onclick: () => say(home, { conversation: t.conversation, approval: t.id, decision: "deny" }) }));
        } else if (t.kind === "look") {
            // Looked at once: what it showed is said here.
            const seen = looked(t.id);
            act = h("div.sm-as-actions", null,
                button("View in tissue", { kind: seen ? null : "primary", disabled: off, onclick: () => {
                    try { window.localStorage.setItem(LOOKED + t.id, "1"); } catch (err) { /* asked again next time */ }
                    home.ws.openViewer();
                } }),
                ...(seen ? (t.outcomes.length ? t.outcomes : [["Yes"], ["No"]]).map(([word]) => button(word.replace(/^If /, "").replace(/^./, (c) => c.toUpperCase()),
                    { kind: "primary", disabled: off, onclick: () => answer(word.replace(/^If /, "")) })) : []),
                cant);
        } else if (t.kind === "info") {
            act = choices(home, t, off, answer);
        } else if (t.kind === "choose") {
            act = choose(t, off, answer, cant);
        } else {
            act = h("div.sm-as-actions", null, button("Add the result", { disabled: off, onclick: () => result(home, t) }), cant);
        }
        return act;
    }

    function card(home, t) {
        const act = controls(home, t);
        const later = t.state === "later";
        return h("section.sm-q-card.sm-t-card" + (later ? ".is-later" : ""), { "data-task": t.id },
            h("div.sm-t-head", null, icon(ICONS[t.kind] || "help", "sm"), h("h2", null, t.title),
                waits(t) ? h("span.sm-t-waits", null, waits(t)) : later ? h("span.sm-t-waits", null, "Set aside") : null),
            h("div.sm-t-body", null,
                h("p", null, [t.detail, t.why].filter(Boolean).join(" ")),
                t.in && t.notebook !== home.id ? h("p.sm-s-note", null, "In " + t.in) : null,
                t.outcomes.length && t.kind !== "choose" ? h("dl.sm-t-outcomes", null, t.outcomes.map(([w, then]) => [h("dt", null, w), h("dd", null, then)])) : null,
                later ? h("div.sm-as-actions", null, button("Back to it", { onclick: () => say(home, { task: t.id, do: "open" }) })) : act));
    }

    /** Information: one of its choices; "Some" says which. */
    function choices(home, t, off, answer) {
        const name = "task-" + t.id;
        const which = h("input.sm-input", { type: "text", maxlength: "300", placeholder: "Which ones?", "aria-label": "Which ones" });
        const save = button("Save", { kind: "primary", onclick: () => { if (which.value.trim()) answer("Some: " + which.value.trim()); else which.focus(); } });
        const more = h("div.sm-t-more", { hidden: true }, which, save);
        return h("div.sm-t-choices", { role: "radiogroup", "aria-label": t.title },
            h("div.sm-t-radios", null, t.choices.map((c) => h("label", null, h("input", { type: "radio", name, disabled: off, onchange: () => {
                if (/^some/i.test(c)) { more.hidden = false; which.focus(); } else answer(c);
            } }), h("span", null, /^some$/i.test(c) ? "Some: choose them" : c)))), more);
    }

    /** A question with answers to choose from: one, or several, each with what it would change; or something else,
     *  in the person's own words. Nothing is sent until Answer. */
    function choose(t, off, answer, cant) {
        const name = "task-" + t.id;
        const then = Object.fromEntries(t.outcomes.map(([w, text]) => [w.replace(/^If /i, "").toLowerCase(), text]));
        const own = h("input.sm-input", { type: "text", maxlength: "300", placeholder: "Your answer", "aria-label": "Something else", disabled: true });
        const send = button("Answer", { kind: "primary", disabled: true, onclick: () => {
            const said = picked();
            if (said.length) answer(t.several ? said : said[0]);
        } });
        const boxes = [];
        const picked = () => boxes.filter((b) => b.input.checked).map((b) => (b.own ? own.value.trim() : b.value)).filter(Boolean);
        const changed = () => {
            const other = boxes.find((b) => b.own);
            own.disabled = off || !other.input.checked;
            more.hidden = !other.input.checked;    // the box is there only once "Something else" is chosen
            send.disabled = off || !picked().length;
        };
        // "None of them" goes alone (tasks.ALONE): ticking it unticks the others, and ticking another unticks it.
        const alone = (value) => /^(none( of (them|these|those|the above))?|neither( of (them|these))?|nothing|not known)\.?$/i.test(String(value).trim());
        const option = (value, isOwn) => {
            const input = h("input", { type: t.several ? "checkbox" : "radio", name, disabled: off, onchange: () => {
                if (t.several && input.checked) boxes.forEach((b) => { if (b.input !== input && (alone(value) || alone(b.value))) b.input.checked = false; });
                changed(); if (isOwn && input.checked) own.focus();
            } });
            boxes.push({ input, value, own: isOwn });
            return h("label.sm-t-option", null, input,
                h("span", null, isOwn ? "Something else" : value, !isOwn && then[value.toLowerCase()] ? h("small", null, then[value.toLowerCase()]) : null));
        };
        own.addEventListener("input", changed);
        const more = h("div.sm-t-more", { hidden: true }, own);
        return h("div.sm-t-choices", { role: t.several ? "group" : "radiogroup", "aria-label": t.title },
            h("div.sm-t-options", null, t.choices.map((c) => option(c, false)), option("", true)),
            more,
            h("div.sm-as-actions", null, send, cant));
    }

    /** An experiment's result, in words. */
    function result(home, t) {
        home.sheet(t.title, "What the experiment showed.", [["value", "Result", "", t.outcomes.length ? t.outcomes[0][1] : ""]],
            (given) => say(home, { task: t.id, do: "answer", value: given.value }));
    }

    // -- the page and the card -----------------------------------------------------------

    Study.LOADS.push(read);

    Study.PAGES.foryou = (home) => {
        const t = home.tasks || { open: [], done: [] };
        const open = home.openDone;
        return [
            h("div.sm-q-title", null, h("div", null, h("h1", null, "For you"),
                h("p", null, t.open.length ? "It goes on with other work while these wait" : "Nothing waits for you"))),
            t.open.map((one) => card(home, one)),
            t.done.length ? h("button.sm-q-fold-line", { type: "button", "aria-expanded": String(Boolean(open)), onclick: () => { home.openDone = !open; home.views.paint(); } },
                icon(open ? "chevD" : "chevR", "xs"), h("span", null, many(t.done_count || t.done.length, "done", "done"))) : null,
            open ? h("section.sm-q-card.sm-s-card", null, t.done.map((d) => h("div.sm-s-row.is-done", null, icon(ICONS[d.kind] || "help", "sm"),
                h("span.sm-s-text", null, d.title, h("small", null, Array.isArray(d.answer) ? d.answer.join(", ") : d.answer)),
                button("Change", { kind: "quiet", onclick: () => say(home, { task: d.id, do: "open" }) })))) : null,
        ];
    };

    Study.CARDS.push((home) => {
        const t = home.tasks || { open: [] };
        const rows = t.open.filter((r) => r.state === "open");
        return h("section.sm-q-card.sm-s-card", { "data-list": "For you" },
            h("div.sm-w-head", null, h("h2", null, "For you"), rows.length ? Study.link("All " + rows.length, () => home.go("foryou")) : null),
            rows.length ? rows.slice(0, 2).map((r) => h("div.sm-s-row", null, icon(ICONS[r.kind] || "help", "sm"),
                h("button.sm-s-text.sm-t-open", { type: "button", onclick: () => home.go("foryou") }, r.title, waits(r) ? h("small", null, waits(r)) : null),
                button(r.kind === "look" ? "Look" : r.kind === "approve" ? "Review" : "Answer", { onclick: () => home.go("foryou") })))
                : h("p.sm-w-none", null, "Nothing waits for you."));
    });

    // -- the chip on the message box -----------------------------------------------------

    function paintChip(ws, n) {
        const a = ws.assistant;
        if (!a || !a.box) return;
        let chip = a.box.querySelector(".sm-t-chip");
        if (!chip) {
            chip = h("button.sm-t-chip", { type: "button", onclick: () => open(ws) });
            const row = a.box.querySelector(".sm-as-row");
            const after = row && row.querySelector(".sm-as-chip");
            if (!row) return;
            row.insertBefore(chip, after ? after.nextSibling : null);
        }
        chip.hidden = !n;
        chip.textContent = n + " for you";
        chip.setAttribute("aria-label", many(n, "task") + " for you. Open them");
    }

    function open(ws) {
        if (!ws.questions) return;
        ws.questions.show("study");
        ws.questions.home().go("foryou");
    }

    /** The count, read when the box opens and again when a turn ends or a run moves. */
    async function count(ws) {
        try { paintChip(ws, (await API.tasks(ws.notebookId)).tasks.open.length); } catch (err) { /* no chip */ }
    }

    return { count, paintChip, open, controls };
})();

// Background jobs (server/jobs.py): one page of switches under the study's home, the
// month's spending and limit beside them; and "While you were away", a line above the
// message box that says once what the jobs did since the person was last here.
window.ScimapJobs = (function () {
    "use strict";
    const { h, icon, button, iconButton } = window.ScimapDom;
    const API = window.ScimapApi;
    const Study = window.ScimapStudy;
    const HEART_MS = 60000;
    const HOURS = { any: "Any time", nights: "Nights, 8 PM to 7 AM" };

    const n = (v) => Math.round(Number(v) || 0).toLocaleString("en-US");

    // -- the page ------------------------------------------------------------------------

    async function read(home) {
        try { home.jobs = (await API.jobs(home.id)).jobs; } catch (err) { home.jobs = { available: false }; }
        return home.jobs;
    }

    async function set(home, body) {
        try { home.jobs = (await API.setJobs(home.id, body)).jobs; } catch (err) { home.ws.refusal(err); }
        home.views.paint();
    }

    Study.LOADS.push(read);
    Study.EXTRAS.push((home) => (home.jobs && home.jobs.available
        ? button("Background jobs", { icon: "cog", onclick: () => home.go("jobs") }) : null));

    Study.PAGES.jobs = (home) => {
        const j = home.jobs;
        if (!j || !j.available) return h("p.sm-q-none", null, "This SCIMAP Pro keeps no study, so nothing runs in the background.");
        const master = window.ScimapUi.toggle({ on: j.on, label: "Background jobs", onChange: (on) => set(home, { on }) });
        const share = Math.min(1, j.used / Math.max(1, j.limit));
        const hours = button(HOURS[j.hours] === HOURS.any ? "Any time" : "Nights", { onclick: (e) => home.ws.menu(e.currentTarget,
            Object.entries(HOURS).map(([key, label]) => ({ label, current: key === j.hours, icon: key === j.hours ? "check" : null, onSelect: () => set(home, { hours: key }) }))) });
        return [
            h("div.sm-q-title", null, h("h1", { "data-tooltip": "They run while Plexora is open. Anything that needs your yes waits in For you." }, "Background jobs"),
                h("span.sm-spacer"), master.node),
            h("section.sm-q-card.sm-j-month" + (j.on ? "" : ".is-off"), null,
                h("div.sm-j-spent", null, h("p", null, h("strong", null, n(j.used)), " of " + n(j.limit) + " credits this month"),
                    h("span.sm-j-meter", { role: "img", "aria-label": Math.round(share * 100) + "% of the monthly limit used" },
                        h("span", { style: { width: Math.round(share * 100) + "%" } }))),
                button("Change limit", { onclick: () => home.sheet("Monthly limit", "What the paid jobs may spend each month, in credits.",
                    [["limit", "Credits a month", String(j.limit)]], (given) => set(home, { limit: given.limit })) }), hours),
            h("section.sm-q-card.sm-j-list" + (j.on ? "" : ".is-off"), null, j.jobs.map((row) => {
                const sw = window.ScimapUi.toggle({ on: row.on, label: row.name, disabled: !row.can ? row.why : !j.on ? "Background jobs are off" : null,
                    onChange: (on) => set(home, { jobs: { [row.key]: on } }) });
                return h("div.sm-j-row" + (row.can ? "" : ".is-later"), null, h("span.sm-j-name", null, row.name),
                    h("span.sm-j-cost", { "data-tooltip": row.can ? null : row.why }, row.can || row.on ? row.cost : "Not yet"), sw.node);
            })),
        ];
    };

    // -- while you were away ---------------------------------------------------------------

    /** Since when, said the way a person would: "6 PM", "yesterday, 6 PM", "Tuesday, 6 PM", "Dec 20, 6 PM". */
    function since(at) {
        const d = new Date(at * 1000);
        const now = new Date();
        const time = d.toLocaleTimeString("en-US", { hour: "numeric", minute: d.getMinutes() ? "2-digit" : undefined });
        const days = Math.round((new Date(now.toDateString()) - new Date(d.toDateString())) / 86400000);
        if (days === 0) return time;
        if (days === 1) return "yesterday, " + time;
        if (days < 7) return d.toLocaleDateString("en-US", { weekday: "long" }) + ", " + time;
        return d.toLocaleDateString("en-US", { month: "short", day: "numeric" }) + ", " + time;
    }

    function card(a, away) {
        const ws = a.ws;
        const close = async () => {
            node.remove();
            try { await API.back(ws.notebookId); } catch (err) { /* told again next time */ }
        };
        const row = (r) => {
            const go = r.go || {};
            const action = go.tasks ? button("Answer", { kind: "primary", onclick: () => { close(); window.ScimapTasks && window.ScimapTasks.open(ws); } })
                : go.question ? button("Look", { onclick: () => { close(); ws.questions.show("research"); } })
                    : go.step ? button("Look", { onclick: () => { close(); ws.questions.show("steps"); ws.questions.openStep(go.step); } }) : null;
            return h("div.sm-j-away-row", null, h("div.sm-s-text", { "data-tooltip": [r.by, r.detail].filter(Boolean).join(" · ") || null }, r.text),
                r.badge ? h("span.sm-j-badge" + (r.badge === "Changed" ? ".is-changed" : ""), null, r.badge) : null, action);
        };
        // One line over the message box until it is opened: what is read on the page stays in sight.
        const rows = h("div.sm-j-away-rows", { hidden: true }, away.rows.slice(-6).reverse().map(row));
        const many = away.rows.length;
        const line = h("button.sm-j-away-line", { type: "button", "aria-expanded": "false",
            "data-tooltip": "Since " + since(away.since) + (away.credits ? " · " + n(away.credits) + " credits" : ""),
            onclick: () => {
                rows.hidden = !rows.hidden;
                line.setAttribute("aria-expanded", String(!rows.hidden));
                line.firstChild.replaceWith(icon(rows.hidden ? "chevR" : "chevD", "xs"));
            } }, icon("chevR", "xs"), h("span", null, "While you were away"), h("span.sm-j-badge", null, many + (many === 1 ? " update" : " updates")));
        const node = h("section.sm-j-away", { role: "status" },
            h("div.sm-j-away-head", null, line,
                away.tasks ? button("Answer " + away.tasks + (away.tasks === 1 ? " task" : " tasks"), { class: "sm-btn-sm", kind: "primary",
                    onclick: () => { close(); window.ScimapTasks && window.ScimapTasks.open(ws); } }) : null,
                iconButton("x", "Close", close)),
            rows);
        return node;
    }

    function show(a, away) {
        const old = a.body.querySelector(".sm-j-away");
        if (old) old.remove();
        if (!away || !away.rows || !away.rows.length) return;
        a.body.insertBefore(card(a, away), a.box);
        a.fold(false);
    }

    /** While the page is open: the server hears it every minute, and whether it is behind other tabs. What happened
     *  while away comes back to a page that is looked at. */
    function watch(a) {
        const beat = async () => {
            if (a.gone) return;
            const hidden = document.hidden;
            try {
                const said = await API.here(a.id, hidden);
                if (!hidden) show(a, said.away);
            } catch (err) { /* the next beat */ }
        };
        clearInterval(a.heart);
        a.heart = setInterval(beat, HEART_MS);
        beat();
    }

    /** The person went on with something: what happened while they were away has been read. */
    function dismiss(a) {
        const card_ = a.body.querySelector(".sm-j-away");
        if (!card_) return;
        card_.remove();
        API.back(a.ws.notebookId).catch(() => null);
    }

    return { watch, since, dismiss };
})();

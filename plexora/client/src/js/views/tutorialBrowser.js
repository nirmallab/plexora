/**
 * tutorialBrowser.js -- Help > Guided Tutorials: every walkthrough, searchable, on its shelves.
 *
 * Loaded on first use by services/tutorials.js, which hands it its API. One native `<dialog>`:
 *
 *   - search over titles, summaries and the questions each tutorial answers ("how do I gate a marker"),
 *   - a Continue card for the tutorial left part way,
 *   - Getting Started / Feature Walkthroughs / Single-cell Analysis / Advanced Workflows, each row with what it covers, how long
 *     it takes and where the user is in it (New, 3 of 8, Done, Updated), and Start, Resume or Restart,
 *   - a tutorial this page cannot run says why, in the plugins' own words ("needs a segmentation mask"),
 *     and offers the sample image when opening data would answer it,
 *   - the one switch for automatic offers.
 *
 * A tutorial with a video shows its thumbnail and a Watch button, which opens its card with the video
 * playing (views/tutorialAbout.js); All / With video / Tour only narrows the list.
 *
 * Classic script: `window.PlexoraTutorialBrowser.open({api, query})`.
 */
(function (global) {
    "use strict";

    const SHELVES = [
        { level: "start", title: "Getting started", blurb: "What you need to open an image and find your way around." },
        { level: "feature", title: "Feature walkthroughs", blurb: "One tool or feature at a time, on your own data." },
        { level: "analysis", title: "Single-cell analysis", blurb: "The analysis notebook, one step at a time." },
        { level: "advanced", title: "Advanced workflows", blurb: "Several tools in the order a study uses them." },
    ];
    const STOP = new Set(("a an and are as at be by can do does for from how i in is it my of on or the this to what "
        + "when where which with you your make create get use using want need way into".split(" ").join(" ")).split(" "));

    let dialog = null;
    let state = null;

    const doc = () => global.document;

    function el(tag, className, text) {
        const node = doc().createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = String(text);
        return node;
    }

    function icon(name, className) {
        const node = el("span", `${className || ""} fas fa-${/^[a-z0-9-]+$/.test(name || "") ? name : "compass"}`);
        node.setAttribute("aria-hidden", "true");
        return node;
    }

    function button(className, text, onClick) {
        const node = el("button", className, text);
        node.type = "button";
        node.addEventListener("click", onClick);
        return node;
    }

    function words(text) {
        return String(text || "").toLowerCase().match(/[a-z0-9]+/g) || [];
    }

    /** How well a tutorial answers the search: every word of it found, weighted to the title. */
    function score(item, query) {
        const wanted = words(query).filter((w) => !STOP.has(w));
        if (!wanted.length) return 1;
        const title = new Set(words(item.title).map((w) => w.replace(/s$/, "")));
        const rest = new Set(words([item.summary, ...(item.questions || []), item.owner].join(" "))
            .map((w) => w.replace(/s$/, "")));
        // Most of the words, not every one: "publication figure" should find the figure tutorial even
        // though no tutorial says "publication".
        let total = 0;
        let hits = 0;
        for (const w of wanted) {
            const stem = w.replace(/s$/, "");
            const prefix = (set) => stem.length > 2 && [...set].some((x) => x.startsWith(stem));
            if (title.has(stem)) { total += 3; hits += 1; }
            else if (rest.has(stem)) { total += 1.5; hits += 1; }
            else if (prefix(title) || prefix(rest)) { total += 1; hits += 1; }
        }
        return hits && hits >= Math.ceil(wanted.length / 2) ? total : 0;
    }

    function badge(item) {
        // A video keeps no progress, so it would read New for good.
        if (!item.available || item.tour === false) return null;
        if (item.updated) return { text: "Updated", kind: "updated" };
        if (item.status === "done") return { text: "Done", kind: "done" };
        const p = item.progress || {};
        if (item.status === "active" && p.total) return { text: `${p.done} of ${p.total}`, kind: "progress" };
        if (!item.status || item.status === "never") return { text: "New", kind: "new" };
        return null;
    }

    /** 402 -> "6:42". */
    function clock(seconds) {
        const s = Math.max(0, Math.round(Number(seconds) || 0));
        return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    }

    function meta(item) {
        const parts = [];
        if (item.video) parts.push(`Video ${clock(item.video.seconds)}`);
        if (item.minutes) parts.push(`About ${item.minutes} min`);
        const p = item.progress || {};
        if (p.total) parts.push(`${p.total} steps`);
        return parts.join(" · ");
    }

    function close() {
        if (dialog && dialog.open) dialog.close();
    }

    async function launch(item, how) {
        close();
        const api = state.api;
        const ok = await api.start(item.id);
        if (ok && how === "restart" && global.PlexoraGuide) global.PlexoraGuide.restart();
    }

    function actions(item) {
        const out = el("div", "plx-tutorial-row-actions");
        const api = state.api;
        // The video needs no data, so it is offered even where the tour cannot run yet.
        const videoOnly = item.tour === false;
        if (item.video && typeof api.watch === "function") {
            const watch = button(`plx-tutorial-row-button${videoOnly ? " is-primary" : ""}`, "",
                () => { close(); api.watch(item.id); });
            watch.append(icon("play", "plx-tutorial-row-button-icon"), doc().createTextNode("Watch"));
            watch.setAttribute("aria-label", `Watch the video: ${item.title}`);
            out.appendChild(watch);
        }
        // A video with no tour yet: Watch is all it has.
        if (videoOnly) return out;
        if (!item.available) {
            if (item.need === "data" && api.sample && api.sample.available()) {
                out.appendChild(button("plx-tutorial-row-button", "Open an example", () => {
                    close();
                    api.sample.open({ then: item.id });
                }));
            }
            return out;
        }
        const s = api.session && api.session();
        const running = s && s.guide === item.id;
        if (running) {
            out.appendChild(button("plx-tutorial-row-button is-primary", "Show", () => {
                close();
                if (global.PlexoraGuide) global.PlexoraGuide.show();
            }));
        } else if (item.status === "active" && (item.progress || {}).done) {
            out.appendChild(button("plx-tutorial-row-button is-quiet", "Restart", () => launch(item, "restart")));
            out.appendChild(button("plx-tutorial-row-button is-primary", "Resume", () => launch(item, "resume")));
        } else if (item.status === "done") {
            out.appendChild(button("plx-tutorial-row-button", "Restart", () => launch(item, "start")));
        } else {
            out.appendChild(button("plx-tutorial-row-button is-primary", "Start", () => launch(item, "start")));
        }
        return out;
    }

    function row(item, i) {
        const li = el("li", "plx-tutorial-row");
        li.style.setProperty("--plx-rise-i", String(Math.min(i, 12)));
        if (!item.available) li.classList.add("is-blocked");
        if (item.status === "done") li.classList.add("is-done");
        li.dataset.tutorial = item.id;
        let mark = el("span", "plx-tutorial-row-icon");
        mark.appendChild(icon(item.icon));
        if (item.video && typeof state.api.thumbnail === "function") {
            // The video's own thumbnail (shipped with Plexora), its length over it.
            mark = el("span", "plx-tutorial-row-thumb");
            const img = el("img");
            img.src = state.api.thumbnail(item.id);
            img.alt = "";
            img.loading = "lazy";
            img.addEventListener("error", () => img.remove());
            mark.append(img, el("span", "plx-tutorial-row-thumb-time", clock(item.video.seconds)));
        }
        const text = el("div", "plx-tutorial-row-words");
        const title = el("div", "plx-tutorial-row-title");
        title.appendChild(el("span", null, item.title));
        const b = badge(item);
        if (b) title.appendChild(el("span", `plx-tutorial-badge is-${b.kind}`, b.text));
        text.appendChild(title);
        text.appendChild(el("div", "plx-tutorial-row-summary", item.summary));
        if (!item.available) {
            const why = el("div", "plx-tutorial-row-reason");
            why.appendChild(icon("circle-info"));
            why.appendChild(el("span", null, item.reason));
            text.appendChild(why);
        } else {
            const line = meta(item);
            if (line) text.appendChild(el("div", "plx-tutorial-row-meta", line));
        }
        li.append(mark, text, actions(item));
        return li;
    }

    function continueCard(items) {
        const s = state.api.session && state.api.session();
        const active = items.find((t) => s && t.id === s.guide)
            || items.find((t) => t.available && t.status === "active" && (t.progress || {}).done > 0);
        if (!active) return null;
        const card = el("section", "plx-tutorials-continue");
        const mark = el("span", "plx-tutorial-row-icon is-accent");
        mark.appendChild(icon(active.icon));
        const text = el("div", "plx-tutorial-row-words");
        text.appendChild(el("div", "plx-tutorials-kicker", "Continue where you left off"));
        text.appendChild(el("div", "plx-tutorial-row-title", active.title));
        const p = active.progress || {};
        if (p.total) {
            const bar = el("div", "plx-tutorials-progress");
            bar.setAttribute("role", "progressbar");
            bar.setAttribute("aria-valuemin", "0");
            bar.setAttribute("aria-valuemax", String(p.total));
            bar.setAttribute("aria-valuenow", String(p.done));
            bar.setAttribute("aria-label", `${p.done} of ${p.total} steps`);
            const fill = el("span", "plx-tutorials-progress-fill");
            fill.style.width = `${Math.round((100 * p.done) / p.total)}%`;
            bar.appendChild(fill);
            text.appendChild(bar);
            text.appendChild(el("div", "plx-tutorial-row-meta", `${p.done} of ${p.total} steps`));
        }
        card.append(mark, text, actions(active));
        return card;
    }

    function render() {
        const list = state.list;
        list.replaceChildren();
        const items = (state.data && state.data.tutorials) || [];
        const query = state.search.value.trim();
        if (!query) {
            const cont = continueCard(items);
            if (cont) list.appendChild(cont);
        }
        let shown = 0;
        let i = 0;
        const show = state.show || "all";
        for (const shelf of SHELVES) {
            let picked = items.filter((t) => t.level === shelf.level
                && (show === "all" || (show === "video") === Boolean(t.video)));
            if (query) {
                picked = picked.map((t) => [score(t, query), t]).filter(([s]) => s > 0)
                    .sort((a, b) => b[0] - a[0]).map(([, t]) => t);
            }
            if (!picked.length) continue;
            shown += picked.length;
            const section = el("section", "plx-tutorials-shelf");
            const head = el("div", "plx-tutorials-shelf-head");
            head.appendChild(el("h3", "plx-tutorials-shelf-title", shelf.title));
            if (!query) head.appendChild(el("p", "plx-tutorials-shelf-blurb", shelf.blurb));
            section.appendChild(head);
            const ul = el("ul", "plx-tutorials-rows");
            for (const item of picked) ul.appendChild(row(item, i++));
            section.appendChild(ul);
            list.appendChild(section);
        }
        if (!shown) {
            const empty = el("div", "plx-tutorials-empty");
            empty.appendChild(icon("compass"));
            empty.appendChild(el("p", null, query ? `No tutorial matches “${query}”.` : "No tutorials are installed."));
            if (query && global.PlexoraHelpMenu) {
                empty.appendChild(button("plx-tutorial-row-button", "Search the documentation", () => {
                    global.PlexoraHelpMenu.openDocs("");
                }));
            }
            list.appendChild(empty);
        }
        state.count.textContent = query ? `${shown} found` : "";
        for (const chip of state.chips) chip.setAttribute("aria-pressed", String(chip.dataset.show === show));
    }

    //: Every Plexora video.
    const VIDEOS = "https://www.youtube.com/@biocognia";

    const SUB = "Short walkthroughs that point at the real controls and wait while you use them.";

    function build() {
        const d = el("dialog", "plx-dialog plx-tutorials");
        d.setAttribute("aria-labelledby", "plx_tutorials_title");
        const head = el("header", "plx-tutorials-head");
        const titles = el("div", "plx-tutorials-titles");
        const title = el("h2", "plx-dialog-title", "Guided Tutorials");
        title.id = "plx_tutorials_title";
        const sub = el("p", "plx-tutorials-sub", SUB);
        // The guide's mark, as on every guide card.
        const overlay = global.PlexoraGuideOverlay;
        if (overlay && typeof overlay.brand === "function") titles.appendChild(overlay.brand(document));
        titles.append(title, sub);
        const x = button("plx-tutorials-close", "", close);
        x.setAttribute("aria-label", "Close");
        x.appendChild(icon("xmark"));
        head.append(titles, x);

        const searchWrap = el("label", "plx-tutorials-search");
        searchWrap.appendChild(icon("magnifying-glass"));
        const search = el("input");
        search.type = "search";
        search.placeholder = "Search, or ask: how do I gate a marker?";
        search.setAttribute("aria-label", "Search tutorials");
        search.autocomplete = "off";
        const count = el("span", "plx-tutorials-count");
        count.setAttribute("aria-live", "polite");
        searchWrap.append(search, count);

        // All, With video, Tour only.
        const filter = el("div", "plx-tutorials-filter");
        filter.setAttribute("role", "group");
        filter.setAttribute("aria-label", "Show");
        const chips = [["all", "All"], ["video", "With video"], ["tour", "Tour only"]].map(([key, text]) => {
            const chip = button("plx-tutorials-filter-chip", text, () => { state.show = key; render(); });
            chip.dataset.show = key;
            chip.setAttribute("aria-pressed", String(key === "all"));
            filter.appendChild(chip);
            return chip;
        });
        const tools = el("div", "plx-tutorials-tools");
        tools.append(searchWrap, filter);

        const list = el("div", "plx-tutorials-list");

        const foot = el("footer", "plx-tutorials-foot");
        const auto = el("label", "plx-tutorials-auto");
        const toggle = el("input");
        toggle.type = "checkbox";
        toggle.className = "plx-tutorials-switch";
        auto.append(toggle, el("span", null, "Offer a tutorial the first time I open a tool"));
        toggle.addEventListener("change", () => state.api.setAuto(toggle.checked).catch(() => {}));
        const channel = el("a", "plx-tutorials-videos", "All videos on YouTube");
        channel.href = VIDEOS;
        channel.target = "_blank";
        channel.rel = "noopener noreferrer";
        channel.appendChild(icon("arrow-up-right-from-square", "plx-tutorials-videos-icon"));
        channel.addEventListener("click", (event) => {
            const desktop = global.PlexoraDesktop;
            if (desktop && typeof desktop.openUrl === "function") {
                event.preventDefault();
                Promise.resolve(desktop.openUrl(VIDEOS)).catch(() => {});
            }
        });
        foot.append(auto, el("span", "plx-guide-spacer"), channel, button("plx-button", "Close", close));

        d.append(head, tools, list, foot);
        search.addEventListener("input", render);
        d.addEventListener("close", () => { state = state ? { ...state, open: false } : state; });
        // A click on the backdrop closes it, as every Plexora dialog does.
        d.addEventListener("click", (event) => { if (event.target === d) close(); });
        doc().body.appendChild(d);
        return { d, search, list, count, toggle, sub, chips, show: "all" };
    }

    async function open(opts = {}) {
        const api = opts.api || global.PlexoraTutorials;
        if (!dialog) {
            const built = build();
            dialog = built.d;
            state = { ...built, api };
        }
        state = { ...state, api, open: true };
        state.search.value = opts.query || "";
        // Opened at the end of a tutorial: it says so, and what to learn next is the list.
        state.sub.textContent = opts.finished ? `You finished ${opts.finished}. Pick what to learn next.` : SUB;
        state.sub.classList.toggle("is-done", Boolean(opts.finished));
        state.list.replaceChildren(el("div", "plx-tutorials-loading", "Loading tutorials…"));
        if (!dialog.open) dialog.showModal();
        if (!opts.finished) state.search.focus();
        try {
            state.data = await api.catalog({ fresh: true });
            state.toggle.checked = state.data.auto !== false;
        } catch (error) {
            state.list.replaceChildren(el("div", "plx-tutorials-empty", "The tutorials could not be loaded."));
            return false;
        }
        render();
        return true;
    }

    global.PlexoraTutorialBrowser = { open, close, _score: score };
})(typeof window !== "undefined" ? window : globalThis);

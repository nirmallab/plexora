/**
 * tutorialAbout.js -- the card a guide opens with: its video, when it has one, to play right here, and
 * Show me how for the in-app tour. Without a video it shows a small picture of the tool instead. Then
 * what the tool is for, in a sentence or two, and a few tips folded under "Tips". Centred, in the
 * guide's lavender (main.css, "Plexora Guide"), before the first step points at anything.
 *
 *   PlexoraTutorialAbout.show({title, summary, about: {purpose, notes, picture}, video: {youtube,
 *                              seconds, start}, thumbnail, minutes, offer, play, tour})
 *       -> Promise<"start" | "later" | "never" | "guides">
 *
 * `offer`: shown because the tool was opened for the first time, so it carries "Don't show again"
 * and "Not now"; otherwise (the user asked for it) it carries "All guides" and Close. Escape or the
 * x is "later". `play` starts the video at once (Help > Guides, Watch). `tour: false` is a video with
 * no in-app tour yet: no Show me how.
 *
 * Nothing reaches YouTube until Play: the thumbnail is Plexora's own (GET /tutorials/<id>/thumbnail),
 * and the player is youtube-nocookie.com's, made on the click. Offline, the card says so and the tour
 * still runs. Loaded by services/tutorials.js on first use, like the tutorials browser.
 */
(function (global) {
    "use strict";

    // -- the pictures ---------------------------------------------------------------
    // Drawn in the guide's own colours: ink, brand, the progress lavenders, and two muted companions
    // for a second and third category. Each is a 360 x 132 diagram, read at a glance.

    const INK = "#282338";
    const MUTED = "#756B88";
    const BRAND = "#62548C";
    const ON = "#8170B2";
    const OFF = "#CBC4DB";
    const SOFT = "#D9D3EA";
    const TEAL = "#6FA3A8";
    const SAND = "#C49A6C";

    const label = (x, y, text, anchor = "middle", fill = MUTED) =>
        `<text x="${x}" y="${y}" text-anchor="${anchor}" fill="${fill}" font-size="11" font-weight="600">${text}</text>`;

    /** Cells as dots on a loose grid, coloured by `pick(i)`. */
    function cells(x0, y0, cols, rows, gap, pick, r = 4.2) {
        let out = "";
        let i = 0;
        for (let row = 0; row < rows; row += 1) {
            for (let col = 0; col < cols; col += 1) {
                const jx = ((i * 37) % 7) - 3;
                const jy = ((i * 53) % 7) - 3;
                out += `<circle cx="${x0 + col * gap + jx}" cy="${y0 + row * gap + jy}" r="${r}" fill="${pick(i, col, row)}"/>`;
                i += 1;
            }
        }
        return out;
    }

    const PICTURES = {
        // A marker's distribution: background on the left, the positive cells to the right, the gate in
        // the valley between them, and the cells it calls under it.
        threshold: () => `
            <line x1="20" y1="96" x2="340" y2="96" stroke="${OFF}" stroke-width="1.5"/>
            <path d="M24 96 C 50 96 58 18 92 18 C 126 18 132 88 168 90 C 196 92 206 52 236 50 C 268 48 290 92 336 95 L336 96 Z"
                  fill="${OFF}" opacity="0.65"/>
            <path d="M178 96 C 196 92 206 52 236 50 C 268 48 290 92 336 95 L336 96 Z" fill="${ON}" opacity="0.75"/>
            <line x1="176" y1="10" x2="176" y2="104" stroke="${BRAND}" stroke-width="2" stroke-dasharray="5 4"/>
            <rect x="150" y="2" width="52" height="16" rx="8" fill="${BRAND}"/>
            <text x="176" y="14" text-anchor="middle" fill="#fff" font-size="10.5" font-weight="700">gate</text>
            ${label(92, 120, "background")}
            ${label(258, 120, "positive cells")}
            ${label(340, 110, "intensity \u2192", "end")}`,

        // Example cells labelled by hand teach the call for the rest.
        classifier: () => `
            ${cells(30, 22, 12, 4, 26, (i, col) => (col + ((i * 7) % 3) > 6 ? ON : OFF), 5)}
            <path d="M190 8 C 168 40 216 70 186 120" fill="none" stroke="${BRAND}" stroke-width="2" stroke-dasharray="5 4"/>
            <circle cx="290" cy="48" r="9" fill="none" stroke="${BRAND}" stroke-width="2"/>
            <circle cx="238" cy="100" r="9" fill="none" stroke="${BRAND}" stroke-width="2"/>
            <circle cx="56" cy="74" r="9" fill="none" stroke="${MUTED}" stroke-width="2" stroke-dasharray="3 3"/>
            <circle cx="108" cy="22" r="9" fill="none" stroke="${MUTED}" stroke-width="2" stroke-dasharray="3 3"/>
            ${label(330, 128, "examples you label", "end", BRAND)}`,

        // Tissue with what QC catches: a blurred patch, a fold, and an area left out.
        qc: () => `
            <defs><filter id="plxAboutBlur"><feGaussianBlur stdDeviation="4"/></filter></defs>
            <path d="M30 70 C 30 20 120 8 190 14 C 280 20 336 40 330 78 C 324 118 240 126 160 122 C 80 118 30 110 30 70 Z"
                  fill="${SOFT}"/>
            ${cells(54, 36, 13, 3, 21, () => ON, 3.4)}
            <circle cx="104" cy="66" r="24" fill="${ON}" opacity="0.55" filter="url(#plxAboutBlur)"/>
            <path d="M190 18 C 206 50 196 80 214 118" fill="none" stroke="${MUTED}" stroke-width="4" stroke-linecap="round" opacity="0.7"/>
            <rect x="248" y="40" width="62" height="54" rx="8" fill="none" stroke="${BRAND}" stroke-width="2" stroke-dasharray="5 4"/>
            ${label(104, 108, "blur")}
            ${label(214, 132, "fold")}
            ${label(279, 108, "left out", "middle", BRAND)}`,

        // Regions drawn on the tissue, each in a named category.
        regions: () => `
            <path d="M30 70 C 30 20 120 8 190 14 C 280 20 336 40 330 78 C 324 118 240 126 160 122 C 80 118 30 110 30 70 Z"
                  fill="${SOFT}"/>
            ${cells(50, 34, 14, 3, 20, () => OFF, 3.2)}
            <path d="M62 44 L 140 30 L 168 74 L 120 108 L 70 96 Z" fill="${ON}" fill-opacity="0.28" stroke="${BRAND}" stroke-width="2"/>
            <rect x="214" y="38" width="88" height="58" rx="6" fill="${TEAL}" fill-opacity="0.25" stroke="${TEAL}" stroke-width="2"/>
            <rect x="84" y="56" width="58" height="20" rx="10" fill="${BRAND}"/>
            <text x="113" y="70" text-anchor="middle" fill="#fff" font-size="10.5" font-weight="700">Tumour</text>
            <rect x="228" y="56" width="60" height="20" rx="10" fill="${TEAL}"/>
            <text x="258" y="70" text-anchor="middle" fill="#fff" font-size="10.5" font-weight="700">Stroma</text>`,

        // Cells on the tissue coloured by a column of the table, with its legend.
        explorer: () => `
            ${cells(26, 20, 10, 4, 24, (i, col) => {
                // Populations cluster in tissue: T cells to one side, tumour to the other, a mix between.
                const at = col + ((i * 7) % 3) - 1;
                return at < 3 ? ON : at > 6 ? SAND : [TEAL, OFF, ON, SAND][(i * 5) % 4];
            }, 5)}
            <rect x="268" y="18" width="78" height="96" rx="10" fill="#fff" fill-opacity="0.6" stroke="${OFF}"/>
            ${[[ON, "T cells"], [TEAL, "B cells"], [SAND, "Tumour"], [OFF, "Other"]].map(([c, t], k) =>
                `<circle cx="282" cy="${36 + k * 21}" r="5" fill="${c}"/><text x="292" y="${40 + k * 21}" fill="${INK}" font-size="10.5">${t}</text>`).join("")}`,

        // Captures arranged on a page, each with its letter and scale bar.
        figure: () => `
            <rect x="96" y="4" width="168" height="124" rx="6" fill="#fff" stroke="${OFF}"/>
            ${[[108, 14], [184, 14], [108, 70], [184, 70]].map(([x, y], k) => `
                <rect x="${x}" y="${y}" width="68" height="48" rx="3" fill="${INK}"/>
                ${cells(x + 10, y + 10, 5, 2, 12, (i) => (i % 3 ? "#7DB3F2" : "#E26B8E"), 2.2)}
                <line x1="${x + 44}" y1="${y + 40}" x2="${x + 62}" y2="${y + 40}" stroke="#fff" stroke-width="2"/>
                <text x="${x + 5}" y="${y + 12}" fill="#fff" font-size="9.5" font-weight="700">${"ABCD"[k]}</text>`).join("")}
            ${label(48, 70, "capture", "middle")}
            <path d="M70 66 L 92 66" stroke="${BRAND}" stroke-width="2" marker-end="url(#plxAboutArrow)"/>
            <defs><marker id="plxAboutArrow" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto">
                <path d="M0 0 L8 4 L0 8 Z" fill="${BRAND}"/></marker></defs>
            ${label(310, 70, "export", "middle")}`,

        // A camera path through the image, as frames of a film.
        video: () => `
            ${[0, 1, 2, 3].map((k) => {
                const x = 20 + k * 84;
                const zoom = 1 + k * 0.45;
                return `<rect x="${x}" y="20" width="72" height="56" rx="4" fill="${INK}"/>
                    <circle cx="${x + 36}" cy="48" r="${8 * zoom}" fill="${ON}" opacity="0.8"/>
                    <circle cx="${x + 36 + 10 * zoom}" cy="${44 - 4 * zoom}" r="${3 * zoom}" fill="#E26B8E"/>
                    ${[0, 1, 2, 3, 4, 5].map((h) => `<rect x="${x + 4 + h * 12}" y="80" width="6" height="4" rx="1" fill="${OFF}"/>`).join("")}`;
            }).join("")}
            <path d="M56 104 C 120 124 220 124 302 104" fill="none" stroke="${BRAND}" stroke-width="2" stroke-dasharray="5 4"/>
            ${label(180, 128, "the camera moves smoothly between views", "middle", BRAND)}`,

        // Molecules drawn as points among the cells' outlines.
        transcripts: () => `
            ${[[70, 54], [140, 44], [214, 62], [286, 48], [104, 104], [180, 104], [254, 108]].map(([x, y]) =>
                `<circle cx="${x}" cy="${y}" r="24" fill="none" stroke="${OFF}" stroke-width="2"/>`).join("")}
            ${Array.from({ length: 70 }, (_, i) => {
                const x = 40 + ((i * 47) % 280);
                const y = 22 + ((i * 29) % 100);
                return `<circle cx="${x}" cy="${y}" r="2.6" fill="${i % 3 === 0 ? TEAL : i % 3 === 1 ? ON : SAND}"/>`;
            }).join("")}
            ${label(180, 130, "each point is one molecule, coloured by gene", "middle", BRAND)}`,

        // Counts in squares on the slide, shaded by a gene's expression.
        bins: () => {
            let out = "";
            for (let row = 0; row < 6; row += 1) {
                for (let col = 0; col < 16; col += 1) {
                    const v = Math.max(0, Math.sin(col / 3) + Math.cos(row / 2) + 0.4) / 2.4;
                    out += `<rect x="${36 + col * 18}" y="${10 + row * 18}" width="16" height="16" rx="2" fill="${BRAND}" opacity="${(0.12 + 0.8 * v).toFixed(2)}"/>`;
                }
            }
            return out + label(180, 130, "each square counts the RNA under it", "middle", BRAND);
        },

        // The licence email, one key per product, and the Plexora key going into Settings.
        licence: () => {
            const mono = 'font-family="ui-monospace, SFMono-Regular, Menlo, monospace"';
            const key = (y, name, value, copy) => `
                <text x="26" y="${y + 13}" fill="${INK}" font-size="10" font-weight="600">${name}</text>
                <rect x="96" y="${y}" width="100" height="19" rx="4" fill="${SOFT}"/>
                <text x="102" y="${y + 13}" fill="${BRAND}" font-size="9.5" font-weight="600" ${mono}>${value}</text>
                ${copy ? `<rect x="184" y="${y + 5}" width="7" height="8" rx="1.5" fill="none" stroke="${BRAND}" stroke-width="1.2"/>
                <rect x="181" y="${y + 7}" width="7" height="8" rx="1.5" fill="${SOFT}" stroke="${BRAND}" stroke-width="1.2"/>` : ""}`;
            return `
                <rect x="14" y="8" width="192" height="108" rx="6" fill="#fff" stroke="${OFF}"/>
                <rect x="26" y="19" width="14" height="10" rx="1.5" fill="none" stroke="${BRAND}" stroke-width="1.4"/>
                <path d="M26.5 19.8 L33 25 L39.5 19.8" fill="none" stroke="${BRAND}" stroke-width="1.4"/>
                <text x="46" y="28" fill="${INK}" font-size="11" font-weight="700">BioCognia</text>
                <text x="194" y="28" text-anchor="end" fill="${MUTED}" font-size="9.5">Your licence keys</text>
                <rect x="26" y="38" width="150" height="4" rx="2" fill="${OFF}"/>
                <rect x="26" y="47" width="112" height="4" rx="2" fill="${OFF}"/>
                ${key(60, "Plexora", "BIOC-7K2Q-…", true)}
                ${key(86, "SCIMAP Pro", "BIOC-R8TW-…", false)}
                <defs><marker id="plxAboutKeyArrow" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto">
                    <path d="M0 0 L8 4 L0 8 Z" fill="${BRAND}"/></marker></defs>
                <path d="M212 69 L 246 69" stroke="${BRAND}" stroke-width="2" stroke-dasharray="4 3" marker-end="url(#plxAboutKeyArrow)"/>
                <text x="254" y="44" fill="${MUTED}" font-size="10" font-weight="600">Licence key</text>
                <rect x="254" y="50" width="94" height="22" rx="4" fill="#fff" stroke="${ON}" stroke-width="1.5"/>
                <text x="261" y="65" fill="${INK}" font-size="9.5" ${mono}>BIOC-7K2Q-…</text>
                <rect x="290" y="80" width="58" height="20" rx="4" fill="${BRAND}"/>
                <text x="319" y="94" text-anchor="middle" fill="#fff" font-size="10" font-weight="600">Activate</text>
                ${label(180, 130, "one key per product, sent by email", "middle", BRAND)}`;
        },
    };

    function picture(name) {
        const draw = PICTURES[name];
        if (!draw) return null;
        const wrap = document.createElement("div");
        wrap.className = "plx-tutorial-about-picture";
        wrap.innerHTML = `<svg viewBox="0 0 360 134" role="img" aria-hidden="true" font-family="Inter, system-ui, sans-serif">${draw()}</svg>`;
        return wrap;
    }

    // -- the card ---------------------------------------------------------------------

    const el = (tag, cls, text) => {
        const node = document.createElement(tag);
        if (cls) node.className = cls;
        if (text !== undefined && text !== null) node.textContent = text;
        return node;
    };

    const svg = (markup) => {
        const span = el("span", "plx-tutorial-about-icon");
        span.setAttribute("aria-hidden", "true");
        span.innerHTML = markup;
        return span;
    };

    const ICONS = {
        close: '<svg viewBox="0 0 16 16" width="14" height="14"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
        play: '<svg viewBox="0 0 24 24" width="30" height="30"><path d="M7 4.5v15l12.5-7.5z" fill="currentColor"/></svg>',
        external: '<svg viewBox="0 0 16 16" width="12" height="12"><path d="M6 3H3v10h10v-3M9 3h4v4M13 3 7 9" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>',
        chevron: '<svg viewBox="0 0 16 16" width="12" height="12"><path d="M6 4l4 4-4 4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
        compass: '<svg viewBox="0 0 20 20" width="15" height="15"><circle cx="10" cy="10" r="8.2" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M12.9 7.1 11.1 11.1 7.1 12.9 8.9 8.9z" fill="currentColor"/></svg>',
        offline: '<svg viewBox="0 0 24 24" width="28" height="28"><path d="M2 8.5a15 15 0 0 1 20 0M5.5 12a10 10 0 0 1 13 0M9 15.5a5 5 0 0 1 6 0M12 19h.01M3 3l18 18" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
    };

    /** 402 -> "6:42". */
    function clock(seconds) {
        const s = Math.max(0, Math.round(Number(seconds) || 0));
        return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    }

    function watchUrl(video) {
        const at = video.start ? `&t=${video.start}s` : "";
        return `https://www.youtube.com/watch?v=${encodeURIComponent(video.youtube)}${at}`;
    }

    function embedUrl(video) {
        const at = video.start ? `&start=${video.start}` : "";
        return `https://www.youtube-nocookie.com/embed/${encodeURIComponent(video.youtube)}`
            + `?autoplay=1&rel=0&modestbranding=1&playsinline=1${at}`;
    }

    /** The user's browser opens it; in the desktop app the shell does (a window has no back button). */
    function openOutside(event, href) {
        const desktop = global.PlexoraDesktop;
        if (desktop && typeof desktop.openUrl === "function") {
            event.preventDefault();
            Promise.resolve(desktop.openUrl(href)).catch(() => {});
        }
    }

    /** The video's frame: Plexora's thumbnail with a play button, then YouTube's player on the click. */
    function videoFrame(video, title, thumbnail, autoplay, tour) {
        const frame = el("div", "plx-tutorial-about-video");
        const offline = () => global.navigator && global.navigator.onLine === false;

        function showOffline() {
            frame.replaceChildren();
            frame.classList.add("is-offline");
            if (thumbnail) {
                const img = el("img");
                img.src = thumbnail;
                img.alt = "";
                frame.appendChild(img);
            }
            const note = el("div", "plx-tutorial-about-video-note");
            note.append(svg(ICONS.offline), el("strong", null, "The video needs an internet connection"));
            if (tour) note.appendChild(el("span", null, "Show me how works offline."));
            frame.appendChild(note);
        }

        function play() {
            if (offline()) { showOffline(); return; }
            const player = el("iframe");
            player.src = embedUrl(video);
            player.title = title;
            player.allow = "autoplay; encrypted-media; picture-in-picture; fullscreen";
            player.allowFullscreen = true;
            player.referrerPolicy = "strict-origin-when-cross-origin";
            frame.replaceChildren(player);
            frame.classList.add("is-playing");
        }

        if (offline()) {
            showOffline();
            return { frame, play: showOffline };
        }
        const button = el("button", "plx-tutorial-about-video-play");
        button.type = "button";
        button.setAttribute("aria-label", `Play the video, ${clock(video.seconds)}`);
        if (thumbnail) {
            const img = el("img");
            img.src = thumbnail;
            img.alt = "";
            // A thumbnail that does not load leaves the play button on the guide's own ground.
            img.addEventListener("error", () => img.remove());
            button.appendChild(img);
        }
        const dot = el("span", "plx-tutorial-about-video-dot");
        dot.appendChild(svg(ICONS.play));
        button.append(dot, el("span", "plx-tutorial-about-video-time", clock(video.seconds)));
        if (video.start) button.appendChild(el("span", "plx-tutorial-about-video-from", `From ${clock(video.start)}`));
        button.addEventListener("click", play);
        frame.appendChild(button);
        if (autoplay) play();
        return { frame, play, button };
    }

    let open = null;

    function show({ title, summary, about, video, thumbnail, minutes, offer, play, tour = true } = {}) {
        if (open) open.finish("later");
        return new Promise((resolve) => {
            const d = el("dialog", "plx-dialog plx-tutorial-about");
            d.setAttribute("aria-labelledby", "plx_tutorial_about_title");
            const overlay = global.PlexoraGuideOverlay;
            const head = el("header", "plx-tutorial-about-head");
            if (overlay && typeof overlay.brand === "function") head.appendChild(overlay.brand(document));
            const close = el("button", "plx-tutorial-about-close");
            close.type = "button";
            close.setAttribute("aria-label", "Close");
            close.innerHTML = ICONS.close;
            head.appendChild(close);

            const body = el("div", "plx-tutorial-about-body");
            const heading = el("h2", "plx-tutorial-about-title", title || "");
            heading.id = "plx_tutorial_about_title";
            body.appendChild(heading);

            let media = null;
            if (video && video.youtube) {
                media = videoFrame(video, title || "Video", thumbnail, Boolean(play), tour);
                body.appendChild(media.frame);
                const meta = el("div", "plx-tutorial-about-meta");
                meta.appendChild(el("span", null, `Video \u00b7 ${clock(video.seconds)}`));
                const link = el("a", "plx-tutorial-about-link", "Open on YouTube");
                link.href = watchUrl(video);
                link.target = "_blank";
                link.rel = "noopener noreferrer";
                link.appendChild(svg(ICONS.external));
                link.addEventListener("click", (event) => openOutside(event, link.href));
                meta.appendChild(link);
                body.appendChild(meta);
            } else {
                const art = picture(about && about.picture);
                if (art) body.appendChild(art);
            }
            const purpose = (about && about.purpose) || summary || "";
            if (purpose) body.appendChild(el("p", "plx-tutorial-about-purpose", purpose));
            const notes = (about && about.notes) || [];
            if (notes.length) {
                const toggle = el("button", "plx-tutorial-about-tips");
                toggle.type = "button";
                toggle.setAttribute("aria-expanded", "false");
                toggle.append(svg(ICONS.chevron), document.createTextNode(`Tips (${notes.length})`));
                const list = el("ul", "plx-tutorial-about-notes");
                list.id = "plx_tutorial_about_notes";
                list.hidden = true;
                toggle.setAttribute("aria-controls", list.id);
                for (const note of notes) list.appendChild(el("li", null, note));
                toggle.addEventListener("click", () => {
                    list.hidden = !list.hidden;
                    toggle.setAttribute("aria-expanded", String(!list.hidden));
                });
                body.append(toggle, list);
            }

            const foot = el("footer", "plx-tutorial-about-foot");
            const button = (text, cls, answer) => {
                const b = el("button", `plx-tutorial-about-btn ${cls || ""}`.trim(), text);
                b.type = "button";
                b.addEventListener("click", () => finish(answer));
                return b;
            };
            if (offer) foot.appendChild(button("Don't show again", "is-quiet", "never"));
            else foot.appendChild(button("All guides", "is-quiet is-link", "guides"));
            foot.appendChild(el("span", "plx-tutorial-about-spacer"));
            const later = button(offer ? "Not now" : "Close", "", "later");
            foot.appendChild(later);
            let go = later;
            if (tour) {
                go = button("", "is-primary", "start");
                go.append(svg(ICONS.compass), document.createTextNode("Show me how"));
                if (minutes) go.appendChild(el("span", "plx-tutorial-about-btn-meta", `\u00b7 ${minutes} min`));
                foot.appendChild(go);
            }
            d.append(head, body, foot);

            let done = false;
            function finish(answer) {
                if (done) return;
                done = true;
                open = null;
                d.classList.add("is-leaving");
                // The player goes with the card: nothing keeps playing behind the tour.
                global.setTimeout(() => { try { d.close(); } catch (error) { /* gone */ } d.remove(); }, 180);
                resolve(answer);
            }
            close.addEventListener("click", () => finish("later"));
            d.addEventListener("cancel", (event) => { event.preventDefault(); finish("later"); });
            // Keys typed here are the card's, not the viewer's shortcuts.
            d.addEventListener("keydown", (event) => event.stopPropagation());
            document.body.appendChild(d);
            open = { finish };
            d.showModal();
            const first = media && media.button && !play ? media.button : go;
            first.focus({ preventScroll: true });
        });
    }

    global.PlexoraTutorialAbout = { show, pictures: Object.keys(PICTURES), _internal: { clock, embedUrl, watchUrl } };
})(typeof window !== "undefined" ? window : globalThis);

/**
 * guideOverlay.js -- what a guided analysis draws: the ring, the coach card,
 * the hidden pill and a polite live region. DOM only; what to draw and where
 * is decided by services/guide.js (the facade), from the engine
 * (guideEngine.js) and the geometry (guidePlacement.js).
 *
 *   const overlay = PlexoraGuideOverlay.create({onAction(name, detail)});
 *   overlay.mount(element)           the host's mount (its tokens apply)
 *   overlay.renderStep(model)        the coach card for a step
 *   overlay.renderTravel(model)      "this step is on another page" + one button
 *   overlay.renderIntro(model)       the offer: what is done, where it starts
 *   overlay.setOffscreen(bool)       the "Off screen · Show me" row
 *   overlay.placeCard(pos)           a PlexoraGuidePlacement result
 *   overlay.ringTo(rect, {arrive, track})
 *   overlay.showPill(mount, text) / hidePill() / hideCard() / hideAll()
 *   overlay.standDown(bool)          under a modal dialog it does not own
 *   overlay.announce(text) / owns(node) / pointerInside() / menuOpen()
 *
 * The rules this file keeps:
 *
 * - NOTHING MODAL. The ring is `position: fixed; pointer-events: none`, so the
 *   whole page stays live; on arrival a soft dim sweeps from about 0.25 to
 *   nothing, and there is no standing dim.
 * - TEXT IS TEXT. Step text comes from guides that an AI may one day write,
 *   so it is drawn with createElement/textContent from a tiny markup
 *   (`rich`): paragraphs on blank lines, `code`, **bold**, "- " lists.
 *   Docs links open only http(s) or a docs-site path.
 * - KEYS STAY IN THE CARD. Every keydown inside the card stops there, so the
 *   page's shortcuts (D D, Z, [ ]) do not fire while the user types or tabs
 *   in it. Escape inside the card hides it and gives focus back to where it
 *   was; there is no global Escape listener, because Escape belongs to the
 *   page's own menus and dialogs.
 * - FOCUS DOES NOT MOVE on a step change. Only when the user pressed a card
 *   button does focus stay in the card across the redraw.
 * - DRAGGABLE by the header; the spot is kept as fractions of the window in
 *   sessionStorage `plexora:guide-pin`.
 *
 * Classic script: `window.PlexoraGuideOverlay` (and globalThis, for node).
 */
(function (global) {
    "use strict";

    const PIN_KEY = "plexora:guide-pin";
    //: Space between the target's edge and the ring.
    const RING_PAD = 4;
    const ARRIVE_MS = 950;
    //: How long a card that goes away takes to fade (the ghost left in its place).
    const LEAVE_MS = 200;
    //: A spotlit control larger than this share of the window is the work itself: nothing is dimmed.
    const SPOT_MAX_SHARE = 0.35;
    //: Below this gap the card's point is enough; beyond it a dashed line joins card and control.
    const LINK_MIN = 36;
    const SVG_NS = "http://www.w3.org/2000/svg";
    const COMPASS_SVG = '<svg class="plx-guide-compass" viewBox="0 0 20 20" width="16" height="16" aria-hidden="true">'
        + '<circle cx="10" cy="10" r="8.2" fill="none" stroke="currentColor" stroke-width="1.5"/>'
        + '<path d="M12.9 7.1 11.1 11.1 7.1 12.9 8.9 8.9z" fill="currentColor"/>'
        + '<circle cx="10" cy="10" r="1" fill="var(--plx-tut-bg, #E4E1F2)"/></svg>';

    function storage(win) {
        try {
            return win.sessionStorage || null;
        } catch (error) {
            return null;
        }
    }

    /** `text` -> nodes under `parent`: paragraphs split on blank lines, lines
     *  starting "- " as a list, `code` and **bold** inline. Never markup. */
    function rich(doc, parent, text) {
        const source = String(text || "").replace(/\r\n?/g, "\n").trim();
        if (!source) return parent;
        for (const block of source.split(/\n[ \t]*\n/)) {
            const lines = block.split("\n").map((line) => line.trim()).filter(Boolean);
            let para = [];
            let list = null;
            const flushPara = () => {
                if (!para.length) return;
                const p = doc.createElement("p");
                inline(doc, p, para.join(" "));
                parent.appendChild(p);
                para = [];
            };
            for (const line of lines) {
                if (/^[-*] /.test(line)) {
                    flushPara();
                    if (!list) {
                        list = doc.createElement("ul");
                        parent.appendChild(list);
                    }
                    const li = doc.createElement("li");
                    inline(doc, li, line.slice(2));
                    list.appendChild(li);
                } else {
                    list = null;
                    para.push(line);
                }
            }
            flushPara();
        }
        return parent;
    }

    function inline(doc, parent, text) {
        const pattern = /`([^`]+)`|\*\*([^*]+)\*\*/g;
        let at = 0;
        let match;
        while ((match = pattern.exec(text)) !== null) {
            if (match.index > at) parent.appendChild(doc.createTextNode(text.slice(at, match.index)));
            const node = doc.createElement(match[1] !== undefined ? "code" : "strong");
            node.textContent = match[1] !== undefined ? match[1] : match[2];
            parent.appendChild(node);
            at = match.index + match[0].length;
        }
        if (at < text.length) parent.appendChild(doc.createTextNode(text.slice(at)));
    }

    /** Only a web address or a docs-site path; anything else is not a link. */
    function safeUrl(win, url) {
        const value = String(url || "").trim();
        if (/^https?:\/\//i.test(value)) return value;
        if (/^[a-z][a-z0-9+.-]*:/i.test(value) || value.startsWith("//")) return null;
        if (!value) return null;
        const help = win.PlexoraHelpMenu;
        return help && typeof help.docsUrl === "function" ? help.docsUrl(value) : null;
    }

    function create(options = {}) {
        const win = options.window || global;
        const doc = options.document || win.document;
        const onAction = typeof options.onAction === "function" ? options.onAction : () => {};

        const el = (tag, className, text) => {
            const node = doc.createElement(tag);
            if (className) node.className = className;
            if (text !== undefined && text !== null) node.textContent = String(text);
            return node;
        };
        const button = (className, label, action, detail) => {
            const node = el("button", className, label);
            node.type = "button";
            node.dataset.action = action;
            if (detail !== undefined) node.dataset.arg = typeof detail === "string" ? detail : JSON.stringify(detail);
            return node;
        };

        // -- the elements -------------------------------------------------------

        const layer = el("div", "plx-guide-layer");
        const ring = el("div", "plx-guide-ring");
        ring.setAttribute("aria-hidden", "true");
        ring.hidden = true;

        const card = el("section", "plx-guide-card");
        card.setAttribute("role", "region");
        card.setAttribute("aria-label", "Guided analysis");
        card.tabIndex = -1;
        card.hidden = true;

        const head = el("header", "plx-guide-head");
        const headText = el("div", "plx-guide-head-text");
        const kicker = el("div", "plx-guide-kicker");
        const stageLabel = el("span", "plx-guide-stage");
        const countLabel = el("span", "plx-guide-count");
        kicker.append(stageLabel, countLabel);
        const dots = el("div", "plx-guide-dots");
        dots.setAttribute("aria-hidden", "true");
        headText.append(kicker, dots);
        const menuToggle = button("plx-guide-icon plx-guide-menu-toggle", "⋯", "menu-toggle");
        menuToggle.setAttribute("aria-label", "Guide options");
        menuToggle.setAttribute("aria-haspopup", "menu");
        menuToggle.setAttribute("aria-expanded", "false");
        menuToggle.title = "Guide options";
        const hideButton = button("plx-guide-icon plx-guide-hide", "×", "hide");
        hideButton.setAttribute("aria-label", "Hide guide");
        hideButton.title = "Hide";
        // Where × ends the guide (setExits), this pauses it to the pill instead.
        const minButton = button("plx-guide-icon plx-guide-minimise", "", "hide");
        minButton.innerHTML = '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">'
            + '<path d="M3.5 8.5h9" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>';
        minButton.setAttribute("aria-label", "Minimise");
        minButton.title = "Minimise (pause)";
        minButton.hidden = true;
        // The guide's mark: a compass and "Plexora Guide", on every guide card and nowhere else.
        const brand = el("div", "plx-guide-brand");
        brand.innerHTML = COMPASS_SVG;
        brand.appendChild(el("span", "plx-guide-brand-name", "Plexora Guide"));
        const brandRow = el("div", "plx-guide-brand-row");
        brandRow.append(brand, el("span", "plx-guide-spacer"), menuToggle, minButton, hideButton);
        head.append(brandRow, headText);

        const menu = el("div", "plx-guide-menu");
        menu.setAttribute("role", "menu");
        menu.setAttribute("aria-label", "Guide options");
        menu.hidden = true;

        const body = el("div", "plx-guide-body");
        const foot = el("footer", "plx-guide-foot");
        const arrow = el("div", "plx-guide-arrow");
        arrow.setAttribute("aria-hidden", "true");
        arrow.hidden = true;
        card.append(head, menu, body, foot, arrow);

        const live = el("div", "plx-guide-live");
        live.setAttribute("role", "status");
        live.setAttribute("aria-live", "polite");

        const pill = el("button", "plx-guide-pill");
        pill.type = "button";
        pill.dataset.action = "pill";
        pill.hidden = true;

        // The tap pointer: drawn on a control nobody has used yet (pointAt).
        const pointer = el("div", "plx-guide-pointer");
        pointer.setAttribute("aria-hidden", "true");
        pointer.hidden = true;
        pointer.innerHTML = '<span class="plx-guide-pointer-ripple"></span>'
            + '<svg class="plx-guide-pointer-hand" viewBox="0 0 24 24" width="30" height="30">'
            + '<path d="M9 11.2V4.6a1.6 1.6 0 0 1 3.2 0v5.2l.3-.1a1.6 1.6 0 0 1 2.3 1.1l.1.2a1.6 1.6 0 0 1 '
            + '2.4 1.1 1.6 1.6 0 0 1 2.3 1.4v3.6c0 3.1-2.3 5.5-5.4 5.5h-1.4c-1.9 0-3.4-.8-4.5-2.3L4.6 '
            + '15.6a1.6 1.6 0 0 1 2.5-2l1.9 2.1z"/></svg>';

        // The spotlight: a soft veil over everything but the control, the host's own places to keep
        // clear (the tissue image, open menus) and what the control opens.
        const svg = (tag, cls) => {
            const node = doc.createElementNS ? doc.createElementNS(SVG_NS, tag) : doc.createElement(tag);
            if (cls) node.setAttribute("class", cls);
            return node;
        };
        // A mask, not an even-odd path: holes that overlap (the control inside the image) stay holes.
        const spot = svg("svg", "plx-guide-spot");
        spot.setAttribute("aria-hidden", "true");
        const maskId = `plx-guide-spot-${Math.random().toString(36).slice(2, 10)}`;
        const defs = svg("defs");
        const mask = svg("mask");
        mask.setAttribute("id", maskId);
        mask.setAttribute("maskUnits", "userSpaceOnUse");
        defs.appendChild(mask);
        const veil = svg("rect", "plx-guide-veil");
        veil.setAttribute("x", "0");
        veil.setAttribute("y", "0");
        veil.setAttribute("mask", `url(#${maskId})`);
        spot.append(defs, veil);
        spot.style.display = "none";
        // The connector: a dashed line from the card to a control it is not beside.
        const link = svg("svg", "plx-guide-link");
        link.setAttribute("aria-hidden", "true");
        const linkPath = svg("path", "plx-guide-link-line");
        const linkDot = svg("circle", "plx-guide-link-dot");
        linkDot.setAttribute("r", "3.5");
        link.append(linkPath, linkDot);
        link.style.display = "none";

        layer.append(spot, link, ring, pointer, card, live);

        let offscreenRow = null;
        let model = null;
        let target = null;          // the control's rect, as the ring has it
        let keep = [];              // rects the spotlight leaves clear
        let cardBox = null;         // where the card was put (not where a glide has it now)
        let placedFor = null;       // the step the card was last put for
        let glideTimer = null;
        let pointerIn = false;
        let returnFocus = null;
        let arriveTimer = null;
        let menuItems = [];

        // -- focus: kept in the card only when it was there ---------------------

        function focusInCard() {
            const active = doc.activeElement;
            return Boolean(active && card.contains(active));
        }

        function keepFocus(draw) {
            const had = focusInCard();
            const active = had ? doc.activeElement : null;
            const action = active && active.dataset ? active.dataset.action : null;
            const arg = active && active.dataset ? active.dataset.arg : null;
            draw();
            if (!had) return;
            if (active && card.contains(active)) return;
            const same = action ? [...card.querySelectorAll("[data-action]")]
                .find((n) => n.dataset.action === action && (n.dataset.arg || null) === (arg || null) && !n.hidden)
                : null;
            (same || card).focus({ preventScroll: true });
        }

        // -- drawing ------------------------------------------------------------

        function drawHead(m) {
            stageLabel.textContent = m.stage || "";
            countLabel.textContent = m.count || "";
            countLabel.hidden = !m.count;
            dots.replaceChildren();
            for (const state of m.dots || []) dots.appendChild(el("span", `plx-guide-dot is-${state}`));
            dots.hidden = !(m.dots && m.dots.length);
        }

        function drawMenu(items) {
            menuItems = items || [];
            menu.replaceChildren();
            for (const item of menuItems) {
                const row = button("plx-guide-menu-item", item.label, "menu", item.id);
                row.setAttribute("role", item.checked === undefined ? "menuitem" : "menuitemcheckbox");
                if (item.checked !== undefined) row.setAttribute("aria-checked", item.checked ? "true" : "false");
                row.tabIndex = -1;
                menu.appendChild(row);
            }
            menuToggle.hidden = !menuItems.length;
        }

        function block(label, text) {
            if (!text) return null;
            const wrap = el("div", "plx-guide-block");
            if (label) wrap.appendChild(el("div", "plx-guide-label", label));
            rich(doc, wrap.appendChild(el("div", "plx-guide-text")), text);
            return wrap;
        }

        function notice(kind, text, action) {
            const row = el("div", `plx-guide-notice is-${kind}`);
            if (text) rich(doc, row.appendChild(el("div", "plx-guide-notice-text")), text);
            if (action) row.appendChild(button("plx-guide-btn plx-guide-notice-action", action.label,
                                               action.action, action.arg));
            return row;
        }

        function docsRow(docs) {
            const links = (docs || []).map((d) => ({ label: d.label, url: safeUrl(win, d.url) }))
                .filter((d) => d.label && d.url);
            if (!links.length) return null;
            const row = el("div", "plx-guide-docs");
            for (const link of links) {
                const a = el("a", "plx-guide-doc", link.label);
                a.href = link.url;
                a.target = "_blank";
                a.rel = "noopener";
                a.dataset.action = "docs";
                a.dataset.arg = link.url;
                row.appendChild(a);
            }
            return row;
        }

        function chooser(choose) {
            if (!choose || !(choose.options || []).length) return null;
            const wrap = el("div", "plx-guide-choose");
            if (choose.prompt) wrap.appendChild(el("div", "plx-guide-label", choose.prompt));
            const list = el("div", "plx-guide-options");
            list.setAttribute("role", "group");
            for (const option of choose.options) {
                const row = button(`plx-guide-option${option.chosen ? " is-chosen" : ""}`, null, "choose",
                                   { stage: choose.stage, option: option.id });
                row.setAttribute("aria-pressed", option.chosen ? "true" : "false");
                const title = el("span", "plx-guide-option-title", option.title);
                row.appendChild(title);
                const tags = [];
                if (option.done) tags.push("Done");
                else if (option.recommended) tags.push("Suggested");
                if (tags.length) row.appendChild(el("span", "plx-guide-option-tag", tags.join(" · ")));
                if (option.summary) row.appendChild(el("span", "plx-guide-option-summary", option.summary));
                list.appendChild(row);
            }
            wrap.appendChild(list);
            return wrap;
        }

        function show() {
            card.hidden = false;
            layer.hidden = false;
        }

        function renderStep(m) {
            // A server state arrives every few seconds and usually changes
            // nothing the card says: then nothing is redrawn, so an open
            // "More", the body's scroll and focus in it are left alone.
            const key = JSON.stringify({ ...m, offscreen: false });
            if (model && model.mode === "step" && model.key === key && !card.hidden) {
                setOffscreen(m.offscreen);
                return;
            }
            const sameStep = Boolean(model && model.mode === "step" && m.id && model.id === m.id);
            const oldMore = sameStep ? body.querySelector(".plx-guide-more") : null;
            const moreWasOpen = Boolean(oldMore && oldMore.open);
            const scrolled = sameStep ? body.scrollTop || 0 : 0;
            model = { ...m, mode: "step", key };
            keepFocus(() => {
                card.dataset.mode = "step";
                card.setAttribute("aria-label", m.region || "Guided analysis");
                drawHead(m);
                drawMenu(m.menu);
                body.replaceChildren();
                card.classList.toggle("is-short", Boolean(m.compact));
                // A short card has a title only when the control alone would not say enough.
                if (m.title || !m.compact) {
                    const title = el("h3", "plx-guide-title");
                    if (m.status === "done") {
                        const tick = el("span", "plx-guide-tick", "✓");
                        tick.setAttribute("aria-label", "Done");
                        title.appendChild(tick);
                    }
                    title.appendChild(doc.createTextNode(m.title || ""));
                    body.appendChild(title);
                }
                offscreenRow = notice("offscreen", "Off screen", { label: "Show me", action: "showme" });
                offscreenRow.hidden = !m.offscreen;
                body.appendChild(offscreenRow);
                for (const n of m.notices || []) body.appendChild(notice(n.kind, n.text, n.action));
                for (const b of m.blocks || []) {
                    const node = block(b.label, b.text);
                    if (node) body.appendChild(node);
                }
                const pick = chooser(m.choose);
                if (pick) body.appendChild(pick);
                if (m.more) {
                    const more = el("details", "plx-guide-more");
                    if (moreWasOpen) more.open = true;
                    more.appendChild(el("summary", null, "More"));
                    rich(doc, more.appendChild(el("div", "plx-guide-text")), m.more);
                    body.appendChild(more);
                }
                const docs = docsRow(m.docs);
                if (docs) body.appendChild(docs);

                foot.replaceChildren();
                const prev = button("plx-guide-btn", m.compact ? "Back" : "Previous", "prev");
                prev.disabled = !m.prev;
                if (m.compact) prev.hidden = !m.prev;
                const showMe = button("plx-guide-btn", "Show me", "showme");
                showMe.hidden = !m.showMe;
                const next = button("plx-guide-btn is-primary", m.next || "Next", "next");
                foot.append(prev, showMe, el("span", "plx-guide-spacer"), next);
            });
            if (scrolled) body.scrollTop = scrolled;
            // A new step's words arrive softly; a redraw of the same step does not flicker.
            if (!sameStep && !card.hidden && !reduced()) {
                body.classList.remove("is-entering");
                void body.offsetWidth;
                body.classList.add("is-entering");
            }
            show();
        }

        function renderTravel(m) {
            model = { ...m, mode: "travel" };
            keepFocus(() => {
                card.dataset.mode = "travel";
                card.setAttribute("aria-label", m.region || "Guided analysis");
                card.classList.toggle("is-short", Boolean(m.compact));
                drawHead({ stage: m.stage, count: m.count, dots: m.dots || [] });
                drawMenu(m.menu);
                body.replaceChildren();
                offscreenRow = null;
                if (m.title) body.appendChild(el("h3", "plx-guide-title", m.title));
                if (m.text) rich(doc, body.appendChild(el("div", "plx-guide-text")), m.text);
                // Going there is the way on, but never the only one: a part of
                // the guide in another place can be stepped back from or skipped.
                const prev = button("plx-guide-btn", "Previous", "prev");
                if (m.canPrev === false) prev.disabled = true;
                foot.replaceChildren(prev, button("plx-guide-btn", "Skip this part", "skippart"), el("span", "plx-guide-spacer"));
                if (m.label) foot.appendChild(button("plx-guide-btn is-primary", m.label, "travel"));
            });
            show();
        }

        function renderIntro(m) {
            model = { ...m, mode: "intro" };
            keepFocus(() => {
                card.dataset.mode = "intro";
                card.setAttribute("aria-label", m.region || m.kicker || "Guided analysis");
                drawHead({ stage: m.kicker || "Guided analysis", count: "", dots: [] });
                drawMenu([]);
                body.replaceChildren();
                offscreenRow = null;
                body.appendChild(el("h3", "plx-guide-title", m.title || ""));
                if (m.meta) body.appendChild(el("div", "plx-guide-meta", m.meta));
                if (m.summary) rich(doc, body.appendChild(el("div", "plx-guide-text")), m.summary);
                if ((m.found || []).length) {
                    const wrap = el("div", "plx-guide-block");
                    wrap.appendChild(el("div", "plx-guide-label", m.foundLabel || "Already in this notebook"));
                    const list = el("ul", "plx-guide-found");
                    for (const line of m.found) list.appendChild(el("li", null, line));
                    wrap.appendChild(list);
                    body.appendChild(wrap);
                }
                const start = block("Starts at", m.startAt);
                if (start) body.appendChild(start);
                foot.replaceChildren();
                // A tutorial's offer always carries its own "Don't show again";
                // the notebook's guide offers the global switch while it is on.
                if (m.neverLabel || m.auto !== false) {
                    foot.appendChild(button("plx-guide-btn is-quiet", m.neverLabel || "Don't show automatically", "intro-never"));
                }
                foot.append(el("span", "plx-guide-spacer"),
                            button("plx-guide-btn", "Not now", "intro-later"),
                            button("plx-guide-btn is-primary", m.startLabel || "Start", "intro-start"));
            });
            show();
        }

        /** × ends the guide and a minimise button pauses it (true), or × hides it (false). */
        function setExits(exits) {
            exits = Boolean(exits);
            minButton.hidden = !exits;
            hideButton.dataset.action = exits ? "close" : "hide";
            hideButton.setAttribute("aria-label", exits ? "Exit tutorial" : "Hide guide");
            hideButton.title = exits ? "Exit tutorial" : "Hide";
        }

        // -- the drag gesture: the hand shows a drag instead of a tap ------------------------

        const dragLabels = [];
        let dragAnims = [];
        let dragKey = "";

        function stopDrag() {
            for (const a of dragAnims) quietCancel(a);
            dragAnims = [];
            dragKey = "";
            pointer.classList.remove("is-dragging");
            for (const l of dragLabels) l.hidden = true;
        }

        function quietCancel(animation) {
            try { animation.cancel(); } catch (error) { /* already gone */ }
        }

        /** Show drags: `paths` is [{from: {x, y}, to: {x, y}, label}], played one after another in one
         *  calm cycle (press, slide, let go), each with its label beside where it ends. Repeats until the
         *  step is done (pointAt(null) or another call); the same paths again change nothing. */
        function dragAt(paths) {
            paths = (paths || []).filter((p) => p && p.from && p.to);
            if (!paths.length || card.hidden || typeof pointer.animate !== "function") {
                stopDrag();
                pointer.hidden = true;
                return;
            }
            const key = JSON.stringify(paths.map((p) => [Math.round(p.from.x), Math.round(p.from.y),
                                                           Math.round(p.to.x), Math.round(p.to.y), p.label || ""]));
            if (key === dragKey && !pointer.hidden) return;
            stopDrag();
            dragKey = key;
            pointer.hidden = false;
            pointer.classList.add("is-dragging");
            pointer.style.transform = "";
            const n = paths.length;
            const span = 1 / n;
            const frames = [];
            const at = (p, scale) => `translate(${Math.round(p.x)}px, ${Math.round(p.y)}px) scale(${scale})`;
            paths.forEach((p, i) => {
                const o = i * span;
                frames.push({ offset: o, transform: at(p.from, 1), opacity: 0 });
                frames.push({ offset: o + span * 0.12, transform: at(p.from, 1), opacity: 1 });
                frames.push({ offset: o + span * 0.24, transform: at(p.from, 0.9), opacity: 1 });
                frames.push({ offset: o + span * 0.7, transform: at(p.to, 0.9), opacity: 1, easing: "ease-out" });
                frames.push({ offset: o + span * 0.8, transform: at(p.to, 1), opacity: 1 });
                frames.push({ offset: o + span * 0.96, transform: at(p.to, 1), opacity: 0 });
            });
            frames.push({ offset: 1, transform: at(paths[n - 1].to, 1), opacity: 0 });
            for (const f of frames) f.easing = f.easing || "ease-in-out";
            const duration = 2600 * n;
            const once = reduced();
            dragAnims.push(pointer.animate(frames, { duration, iterations: once ? 1 : Infinity, fill: "forwards" }));
            paths.forEach((p, i) => {
                let label = dragLabels[i];
                if (!label) {
                    label = el("div", "plx-guide-drag-label");
                    label.setAttribute("aria-hidden", "true");
                    layer.appendChild(label);
                    dragLabels[i] = label;
                }
                label.textContent = p.label || "";
                label.hidden = !p.label;
                label.style.left = `${Math.round(p.to.x)}px`;
                label.style.top = `${Math.round(p.to.y - 34)}px`;
                const o = i * span;
                dragAnims.push(label.animate([
                    { offset: 0, opacity: 0 },
                    { offset: Math.max(0, o + span * 0.3), opacity: 0 },
                    { offset: o + span * 0.45, opacity: 1 },
                    { offset: o + span * 0.92, opacity: 1 },
                    { offset: Math.min(1, o + span * 0.99), opacity: 0 },
                    { offset: 1, opacity: 0 },
                ], { duration, iterations: once ? 1 : Infinity, fill: "forwards" }));
            });
            for (let i = paths.length; i < dragLabels.length; i += 1) dragLabels[i].hidden = true;
        }

        /** The tap pointer at a control's rect, or away with null. `where`: "start" (near a name or a
         *  label; the default), "middle", or "space" (the empty part of a row, after its words). */
        function pointAt(rect, where) {
            stopDrag();
            if (!rect || card.hidden) {
                pointer.hidden = true;
                return;
            }
            // On a control, near its start; on a large area (the image), in its middle.
            const large = rect.width > 400 && rect.height > 200;
            const x = where === "space" ? rect.left + rect.width * 0.7
                : where === "middle" || large ? rect.left + rect.width / 2
                    : rect.left + Math.min(rect.width / 2, 60);
            const y = rect.top + (large ? rect.height / 2 : Math.min(rect.height / 2, 30));
            pointer.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
            pointer.hidden = false;
        }

        function setOffscreen(on) {
            if (offscreenRow) offscreenRow.hidden = !on;
            if (model) model.offscreen = Boolean(on);
        }

        function placeCard(pos) {
            if (!pos) return;
            // A new step's place is glided to; a scroll or a resize follows at once.
            const forStep = model ? `${model.mode}:${model.id || ""}` : "";
            if (placedFor !== null && placedFor !== forStep && cardBox && !card.hidden && !drag && !reduced()) {
                card.classList.add("is-gliding");
                if (glideTimer) win.clearTimeout(glideTimer);
                glideTimer = win.setTimeout(() => { glideTimer = null; card.classList.remove("is-gliding"); }, 420);
            }
            placedFor = forStep;
            const size = cardSize();
            cardBox = { left: pos.left, top: pos.top,
                        width: pos.mode === "compact" ? pos.width : size.width,
                        height: pos.mode === "compact" ? Math.min(pos.height, size.height) : size.height };
            card.style.left = `${Math.round(pos.left)}px`;
            card.style.top = `${Math.round(pos.top)}px`;
            const compact = pos.mode === "compact";
            card.classList.toggle("is-compact", compact);
            card.style.width = compact ? `${Math.round(pos.width)}px` : "";
            card.style.maxHeight = compact ? `${Math.round(pos.height)}px` : "";
            card.dataset.side = pos.side || "";
            card.dataset.placement = pos.mode || "";
            if (pos.arrow) {
                arrow.hidden = false;
                arrow.dataset.side = pos.arrow.side;
                const vertical = pos.arrow.side === "left" || pos.arrow.side === "right";
                arrow.style.top = vertical ? `${pos.arrow.offset}px` : "";
                arrow.style.left = vertical ? "" : `${pos.arrow.offset}px`;
            } else {
                arrow.hidden = true;
            }
            drawLink();
        }

        // -- the spotlight and the connector -----------------------------------

        function viewSize() {
            return { w: win.innerWidth || 1024, h: win.innerHeight || 768 };
        }

        /** Rects the spotlight leaves clear besides the control (the host's, and what the control opens). */
        function setKeep(rects) {
            keep = (rects || []).filter((r) => r && r.width > 0 && r.height > 0);
            drawSpot();
        }

        function drawSpot() {
            const { w, h } = viewSize();
            const share = target ? (target.width * target.height) / (w * h) : 1;
            if (!target || card.hidden || share > SPOT_MAX_SHARE) {
                spot.classList.remove("is-on");
                spot.style.display = "none";
                return;
            }
            spot.setAttribute("viewBox", `0 0 ${w} ${h}`);
            spot.setAttribute("width", String(w));
            spot.setAttribute("height", String(h));
            const pad = RING_PAD + 2;
            const holes = [{ left: target.left - pad, top: target.top - pad,
                             width: target.width + 2 * pad, height: target.height + 2 * pad }, ...keep];
            const rect = (x, y, rw, rh, fill, r) => {
                const node = svg("rect");
                node.setAttribute("x", String(Math.round(x)));
                node.setAttribute("y", String(Math.round(y)));
                node.setAttribute("width", String(Math.max(0, Math.round(rw))));
                node.setAttribute("height", String(Math.max(0, Math.round(rh))));
                node.setAttribute("fill", fill);
                if (r) node.setAttribute("rx", String(r));
                return node;
            };
            mask.replaceChildren(rect(0, 0, w, h, "white"),
                                 ...holes.map((r) => rect(r.left, r.top, r.width, r.height, "black", 10)));
            veil.setAttribute("width", String(w));
            veil.setAttribute("height", String(h));
            const was = spot.style.display !== "none";
            spot.style.display = "";
            if (!was) { void spot.getBoundingClientRect(); }
            spot.classList.add("is-on");
        }

        /** The point of `r` nearest to (x, y). */
        function nearest(r, x, y) {
            return { x: Math.max(r.left, Math.min(x, r.left + r.width)),
                     y: Math.max(r.top, Math.min(y, r.top + r.height)) };
        }

        function drawLink() {
            if (!target || !cardBox || card.hidden || drag) {
                link.style.display = "none";
                return;
            }
            const t = { left: target.left - RING_PAD, top: target.top - RING_PAD,
                        width: target.width + 2 * RING_PAD, height: target.height + 2 * RING_PAD };
            const from = nearest(cardBox, t.left + t.width / 2, t.top + t.height / 2);
            const to = nearest(t, from.x, from.y);
            const length = Math.hypot(to.x - from.x, to.y - from.y);
            // Beside the control the card's point says enough; inside it there is nothing to join.
            if (length < LINK_MIN || !arrow.hidden) {
                link.style.display = "none";
                return;
            }
            const { w, h } = viewSize();
            link.setAttribute("viewBox", `0 0 ${w} ${h}`);
            link.setAttribute("width", String(w));
            link.setAttribute("height", String(h));
            // A gentle bow, not a ruler line.
            const mx = (from.x + to.x) / 2, my = (from.y + to.y) / 2;
            const bow = Math.min(40, length * 0.18);
            let nx = -(to.y - from.y) / length, ny = (to.x - from.x) / length;
            // Bowed toward the middle of the window, away from the edge the controls line.
            if (nx * (w / 2 - mx) + ny * (h / 2 - my) < 0) { nx = -nx; ny = -ny; }
            const d = `M${from.x.toFixed(1)},${from.y.toFixed(1)}Q${(mx + nx * bow).toFixed(1)},${(my + ny * bow).toFixed(1)} `
                + `${to.x.toFixed(1)},${to.y.toFixed(1)}`;
            const changed = linkPath.getAttribute("d") !== d;
            linkPath.setAttribute("d", d);
            linkDot.setAttribute("cx", to.x.toFixed(1));
            linkDot.setAttribute("cy", to.y.toFixed(1));
            const wasShown = link.style.display !== "none";
            link.style.display = "";
            // It draws itself in when it is new or the step moved it, then rests.
            if ((!wasShown || (changed && card.classList.contains("is-gliding"))) && !reduced()) {
                link.classList.remove("is-drawing");
                void link.getBoundingClientRect();
                link.classList.add("is-drawing");
            }
        }

        function cardSize() {
            return { width: card.offsetWidth || 340, height: card.offsetHeight || 220 };
        }

        // -- the ring -----------------------------------------------------------

        function reduced() {
            try {
                if (doc.documentElement && doc.documentElement.classList
                        && doc.documentElement.classList.contains("plx-reduced-motion")) return true;
                return Boolean(win.matchMedia && win.matchMedia("(prefers-reduced-motion: reduce)").matches);
            } catch (error) {
                return false;
            }
        }

        function ringTo(rect, opts = {}) {
            target = rect ? { left: rect.left, top: rect.top, width: rect.width, height: rect.height } : null;
            drawSpot();
            drawLink();
            if (!rect) {
                ring.hidden = true;
                ring.classList.remove("is-arriving", "is-tracking");
                return;
            }
            const wasHidden = ring.hidden;
            ring.classList.toggle("is-tracking", Boolean(opts.track) || wasHidden);
            ring.style.width = `${Math.round(rect.width + 2 * RING_PAD)}px`;
            ring.style.height = `${Math.round(rect.height + 2 * RING_PAD)}px`;
            ring.style.transform = `translate(${Math.round(rect.left - RING_PAD)}px, ${Math.round(rect.top - RING_PAD)}px)`;
            ring.hidden = false;
            if (wasHidden && !opts.track) {
                // Placed where it is, then free to travel from there.
                void ring.offsetWidth;
                ring.classList.remove("is-tracking");
            }
            if (opts.arrive && !reduced()) {
                ring.classList.remove("is-arriving");
                void ring.offsetWidth;
                ring.classList.add("is-arriving");
                if (arriveTimer) win.clearTimeout(arriveTimer);
                arriveTimer = win.setTimeout(() => {
                    arriveTimer = null;
                    ring.classList.remove("is-arriving");
                }, ARRIVE_MS);
            }
        }

        // -- the pill, the layer ------------------------------------------------

        function showPill(mount, text) {
            pill.textContent = text || "Guide";
            pill.setAttribute("aria-label", `Show the guide: ${text || ""}`.trim());
            const parent = mount || layer;
            pill.classList.toggle("is-floating", !mount);
            if (pill.parentNode !== parent) parent.appendChild(pill);
            pill.hidden = false;
        }

        function hidePill() {
            pill.hidden = true;
        }

        function hideCard() {
            closeMenu(false);
            // Focus inside a card that goes away goes back to where it was.
            if (!card.hidden && focusInCard()) {
                const back = returnFocus;
                returnFocus = null;
                if (back && back.focus && back.isConnected !== false) back.focus({ preventScroll: true });
                else if (doc.activeElement && doc.activeElement.blur) doc.activeElement.blur();
            }
            leave();
            card.hidden = true;
            arrow.hidden = true;
            stopDrag();
            pointer.hidden = true;
            placedFor = null;
            ringTo(null);
        }

        /** A card that goes away (closed, minimised) fades where it was: an inert copy of it does,
         *  so the card itself is hidden at once and nothing that reads it waits. */
        function leave() {
            if (card.hidden || reduced() || !card.cloneNode || !layer.isConnected) return;
            const ghost = card.cloneNode(true);
            ghost.removeAttribute("id");
            ghost.setAttribute("aria-hidden", "true");
            ghost.setAttribute("inert", "");
            ghost.tabIndex = -1;
            ghost.classList.add("is-leaving");
            ghost.classList.remove("is-gliding");
            layer.appendChild(ghost);
            win.setTimeout(() => ghost.remove(), LEAVE_MS + 40);
        }

        function hideAll() {
            hideCard();
            hidePill();
        }

        function mount(parent) {
            const target = parent || doc.body;
            if (target && layer.parentNode !== target) target.appendChild(layer);
        }

        /** The host's stacking level (above its own floats, below its menus
         *  and dialogs); the stylesheet's default otherwise. */
        function setZ(z) {
            const set = z !== undefined && z !== null && z !== "";
            for (const node of [layer, pill]) {
                if (set && node.style.setProperty) node.style.setProperty("--plx-guide-z", String(z));
                else if (!set && node.style.removeProperty) node.style.removeProperty("--plx-guide-z");
            }
        }

        function standDown(on) {
            layer.classList.toggle("is-standing-down", Boolean(on));
        }

        function announce(text) {
            live.textContent = "";
            if (text) live.textContent = String(text);
        }

        function owns(node) {
            return Boolean(node && (layer.contains(node) || pill.contains(node)));
        }

        // -- menu ---------------------------------------------------------------

        function onOutsidePress(event) {
            if (menu.contains(event.target) || menuToggle.contains(event.target)) return;
            closeMenu(false);
        }

        function openMenu() {
            if (!menuItems.length) return;
            menu.hidden = false;
            menuToggle.setAttribute("aria-expanded", "true");
            doc.addEventListener("pointerdown", onOutsidePress, true);
            const first = menu.querySelector("[data-action]");
            if (first) first.focus({ preventScroll: true });
        }

        function closeMenu(refocus) {
            if (menu.hidden) return;
            menu.hidden = true;
            menuToggle.setAttribute("aria-expanded", "false");
            doc.removeEventListener("pointerdown", onOutsidePress, true);
            if (refocus) menuToggle.focus({ preventScroll: true });
        }

        // -- events -------------------------------------------------------------

        function act(name, node) {
            let detail = null;
            if (node && node.dataset && node.dataset.arg !== undefined) {
                const raw = node.dataset.arg;
                try {
                    detail = raw && (raw[0] === "{" || raw[0] === "[") ? JSON.parse(raw) : raw;
                } catch (error) {
                    detail = raw;
                }
            }
            onAction(name, detail);
        }

        function onClick(event) {
            const node = event.target && event.target.closest ? event.target.closest("[data-action]") : null;
            if (!node || !owns(node)) return;
            const action = node.dataset.action;
            if (action === "docs") {
                const desktop = win.PlexoraDesktop;
                if (desktop && typeof desktop.openUrl === "function") {
                    event.preventDefault();
                    Promise.resolve(desktop.openUrl(node.dataset.arg)).catch(() => {});
                }
                return;
            }
            if (node.disabled) return;
            if (action === "menu-toggle") {
                if (menu.hidden) openMenu();
                else closeMenu(true);
                return;
            }
            if (action === "menu") {
                closeMenu(true);
                act("menu", node);
                return;
            }
            act(action, node);
        }

        function onKeydown(event) {
            // Nothing typed or pressed in the card reaches the page's shortcuts.
            event.stopPropagation();
            if (event.key === "Escape") {
                event.preventDefault();
                if (!menu.hidden) {
                    closeMenu(true);
                    return;
                }
                // Hide; hideCard() gives focus back to where it came from.
                onAction("hide", { via: "escape" });
                return;
            }
            if (!menu.hidden && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
                event.preventDefault();
                const rows = [...menu.querySelectorAll("[data-action]")];
                const at = rows.indexOf(doc.activeElement);
                const step = event.key === "ArrowDown" ? 1 : -1;
                const next = rows[(at + step + rows.length) % rows.length];
                if (next) next.focus({ preventScroll: true });
            }
        }

        function onFocusIn(event) {
            const from = event.relatedTarget;
            if (from && !card.contains(from)) returnFocus = from;
        }

        // Pressing a card button with the mouse does not always focus it
        // (Safari), so where focus was is read on the way down as well.
        function onPointerDown(event) {
            const active = doc.activeElement;
            if (active && active !== doc.body && !card.contains(active)) returnFocus = active;
            if (event.button !== undefined && event.button !== 0) return;
            const handle = event.target && event.target.closest ? event.target.closest(".plx-guide-head") : null;
            if (!handle || (event.target.closest && event.target.closest("button"))) return;
            startDrag(event);
        }

        // -- drag ---------------------------------------------------------------

        let drag = null;

        function startDrag(event) {
            drag = { x: event.clientX, y: event.clientY,
                     left: parseFloat(card.style.left) || 0, top: parseFloat(card.style.top) || 0,
                     id: event.pointerId, moved: false };
            try {
                if (event.pointerId !== undefined && head.setPointerCapture) head.setPointerCapture(event.pointerId);
            } catch (error) {
                // A synthetic pointer cannot be captured.
            }
            card.classList.add("is-dragging");
        }

        function onPointerMove(event) {
            if (!drag) return;
            const dx = event.clientX - drag.x;
            const dy = event.clientY - drag.y;
            if (!drag.moved && Math.hypot(dx, dy) < 3) return;
            drag.moved = true;
            const size = cardSize();
            const vw = win.innerWidth || 1024;
            const vh = win.innerHeight || 768;
            const left = Math.max(0, Math.min(vw - size.width, drag.left + dx));
            const top = Math.max(0, Math.min(vh - Math.min(size.height, 48), drag.top + dy));
            card.style.left = `${Math.round(left)}px`;
            card.style.top = `${Math.round(top)}px`;
            arrow.hidden = true;
            link.style.display = "none";
        }

        function onPointerUp() {
            if (!drag) return;
            const moved = drag.moved;
            drag = null;
            card.classList.remove("is-dragging");
            if (!moved) return;
            const size = cardSize();
            cardBox = { left: parseFloat(card.style.left) || 0, top: parseFloat(card.style.top) || 0,
                        width: size.width, height: size.height };
            drawLink();
            const vw = win.innerWidth || 1024;
            const vh = win.innerHeight || 768;
            const pinned = { x: (parseFloat(card.style.left) || 0) / vw, y: (parseFloat(card.style.top) || 0) / vh };
            const store = storage(win);
            try {
                if (store) store.setItem(PIN_KEY, JSON.stringify(pinned));
            } catch (error) {
                // Storage full or refused: the card stays where it was dropped.
            }
            onAction("pinned", pinned);
        }

        /** The user's spot as window pixels, or null. */
        function pin() {
            const store = storage(win);
            if (!store) return null;
            try {
                const saved = JSON.parse(store.getItem(PIN_KEY) || "null");
                if (!saved || !Number.isFinite(saved.x) || !Number.isFinite(saved.y)) return null;
                return { left: saved.x * (win.innerWidth || 1024), top: saved.y * (win.innerHeight || 768) };
            } catch (error) {
                return null;
            }
        }

        function unpin() {
            const store = storage(win);
            try {
                if (store) store.removeItem(PIN_KEY);
            } catch (error) {
                // Nothing to forget.
            }
        }

        card.addEventListener("click", onClick);
        card.addEventListener("keydown", onKeydown);
        card.addEventListener("focusin", onFocusIn);
        card.addEventListener("pointerdown", onPointerDown);
        card.addEventListener("pointermove", onPointerMove);
        card.addEventListener("pointerup", onPointerUp);
        card.addEventListener("pointercancel", onPointerUp);
        card.addEventListener("pointerenter", () => { pointerIn = true; });
        card.addEventListener("pointerleave", () => { pointerIn = false; });
        pill.addEventListener("click", (event) => onClick(event));
        pill.addEventListener("keydown", (event) => event.stopPropagation());

        function destroy() {
            closeMenu(false);
            if (arriveTimer) win.clearTimeout(arriveTimer);
            if (glideTimer) win.clearTimeout(glideTimer);
            layer.remove();
            pill.remove();
        }

        return {
            layer, card, ring, pill, live,
            mount, setZ, renderStep, renderTravel, renderIntro, setOffscreen, placeCard, cardSize,
            ringTo, pointAt, dragAt, setExits, setKeep, showPill, hidePill, hideCard, hideAll, standDown, announce, owns,
            pointerInside: () => pointerIn || Boolean(drag),
            menuOpen: () => !menu.hidden,
            cardVisible: () => !card.hidden,
            focusInside: focusInCard,
            mode: () => (model ? model.mode : null),
            pin, unpin, destroy,
        };
    }

    /** The guide's mark (compass and "Plexora Guide"), for a guide card drawn elsewhere. */
    function brand(doc) {
        const node = doc.createElement("div");
        node.className = "plx-guide-brand";
        node.innerHTML = COMPASS_SVG;
        const name = doc.createElement("span");
        name.className = "plx-guide-brand-name";
        name.textContent = "Plexora Guide";
        node.appendChild(name);
        return node;
    }

    const api = { create, brand, rich: (doc, parent, text) => rich(doc, parent, text), PIN_KEY };
    global.PlexoraGuideOverlay = api;
    if (typeof globalThis !== "undefined" && globalThis !== global) {
        globalThis.PlexoraGuideOverlay = api;
    }
})(typeof window !== "undefined" ? window : globalThis);

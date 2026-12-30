// SCIMAP notebook: the sheet.
//
// One surface over the notebook for work that needs the whole page: View data and the Cell Type Builder. It sits
// under the notebook's header and covers both sidebars and the step column. The header stays in view, so the
// notebook's name and data remain on screen and the sheet reads as part of the notebook, not as a new page.
//
// ScimapSheet.open(ws, options) -> { el, head, body, grew, close() }
//   label     the dialog's accessible name
//   cls       extra classes on the sheet ("sm-dv", "sm-ctb")
//   head      nodes for the head row (a title from ScimapSheet.title(), then the sheet's own controls)
//   body      the node under the head
//   origin    the element that was clicked. The sheet grows out of it: it is laid out full size at once and only
//             its clip runs from that box to the whole sheet, so nothing inside is scaled. With no origin, or
//             one out of sight, it rises 18px and fades in (View data's motion).
//   closeTo() the element to shrink back into, read when the sheet closes (after onClose has redrawn it).
//             With none, the sheet falls 12px and fades out.
//   focus     the element to focus once open (default: the first control in the body, else the close button)
//   onEscape(e) runs before Escape closes the sheet; returning true means the key was used (cleared a selection)
//   onClose() runs first on close, before anything moves. onClosed() runs once the sheet is gone.
// prefers-reduced-motion: a 120ms crossfade, nothing moves.
//
// While open: focus moves in and Tab stays inside, the notebook body is inert, Escape closes (after any open
// popover or dialog, which answer it first), and the browser's Back button closes. When it closes, focus returns
// to the element that opened it. Opening a sheet while one is open replaces it in place: no growth, the new
// contents fade in, and one Back still closes it.

window.ScimapSheet = (function () {
    "use strict";

    const RM = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
    const FULL = "inset(0px 0px 0px 0px round 0px)";
    const EASE_OUT = "cubic-bezier(0.16, 1, 0.3, 1)";
    const EASE_IN = "cubic-bezier(0.4, 0, 1, 1)";
    // Softer at the start than ease-out, so the growth itself is seen: ease-out is 85% there by a third of the time.
    const GROW = "cubic-bezier(0.3, 0, 0, 1)";
    const SHRINK = "cubic-bezier(0.3, 0, 0.1, 1)";

    let current = null;
    let swallow = 0;   // our own history.back() calls still to arrive as popstate

    // Back closes the sheet. The router's listener runs before this one (listeners on window run in the order
    // they were added, capturing or not), and it leaves a popstate to the page already on screen alone
    // (appRouter.js): the sheet's entry has the notebook's own address, so this one answers it.
    window.addEventListener("popstate", (e) => {
        if (swallow > 0) { swallow -= 1; e.stopImmediatePropagation(); return; }
        if (current && current.pushed && current.el.isConnected) {
            current.pushed = false;
            e.stopImmediatePropagation();
            current.close();
        }
    }, true);

    // Every animation a sheet starts, by the element it runs on, so it can be cancelled by reference: once that
    // element is out of the document (a notebook drawn again under a closing sheet) its getAnimations() is empty,
    // though a fade with fill: forwards still holds it at opacity 0 and comes back with it.
    const started = new WeakMap();

    function anim(el, frames, options) {
        if (!el || !el.animate) return null;
        let a;
        try { a = el.animate(frames, options); } catch (error) { return null; }
        if (!started.has(el)) started.set(el, new Set());
        const list = started.get(el);
        list.add(a);
        if (a && a.addEventListener) {
            const forget = () => list.delete(a);
            a.addEventListener("cancel", forget);
            a.addEventListener("remove", forget);   // replaced by a later one: no longer held
        }
        return a;
    }

    /** Cancel every animation left on `el`: the ones a sheet started (found even out of the document), then any
     *  other the document still lists for it. */
    function clearFades(el) {
        if (!el) return;
        const list = started.get(el);
        if (list) { [...list].forEach((a) => { try { a.cancel(); } catch (error) { /* gone */ } }); list.clear(); }
        if (el.getAnimations) el.getAnimations().forEach((a) => a.cancel());
    }

    // Whatever must happen when an animation ends never waits on its finish event alone (a background tab may hold
    // it): a timer backs it up.
    function after(a, ms, fn) {
        let done = false;
        const go = () => { if (!done) { done = true; fn(); } };
        if (a) a.onfinish = go;
        setTimeout(go, (a ? ms : 0) + 40);
    }

    function headerBottom(root) {
        const header = root.querySelector(".sm-header");
        return header ? Math.round(header.getBoundingClientRect().bottom) : 0;
    }

    // The clip that shows only `el`'s box, in the sheet's own coordinates, and its background colour; null when
    // there is no box to grow from or shrink into.
    function clipOf(el, top) {
        if (!el || !el.isConnected) return null;
        const r0 = el.getBoundingClientRect();
        const W = window.innerWidth, H = window.innerHeight;
        if (!r0.width || !r0.height || r0.top > H - 12 || r0.bottom < 0) return null;
        // A button in the top bar, just above the sheet (View data, ROIs, Subsets): the sheet grows from, and
        // shrinks into, a box of the button's width at its own top edge, right under the button.
        const above = r0.bottom < top + 12;
        const b = above ? { top, bottom: top + Math.min(r0.height, 28), left: r0.left, right: r0.right } : r0;
        const cs = getComputedStyle(el);
        const r = parseFloat(cs.borderTopLeftRadius) || 6;
        const bg = /^rgba\(.*,\s*0\)$|^transparent$/.test(cs.backgroundColor) ? "#ffffff" : cs.backgroundColor;
        const px = (v) => Math.max(0, Math.round(v * 10) / 10) + "px";
        return { clip: "inset(" + px(b.top - top) + " " + px(W - b.right) + " " + px(H - b.bottom) + " " + px(b.left) + " round " + r + "px)", bg };
    }

    const FOCUSABLE = "button:not([disabled]), [href], input:not([disabled]):not([type=hidden]), select:not([disabled]), " +
        "textarea:not([disabled]), [tabindex]:not([tabindex='-1'])";
    function focusables(el) {
        return Array.from(el.querySelectorAll(FOCUSABLE)).filter((x) => x.offsetParent !== null || x === document.activeElement);
    }

    /** The head row's title: an icon tile, the name, and a line under it. */
    function title(iconNode, name, sub, guide) {
        const { h } = window.ScimapDom;
        const line = h("p", null, sub || "");
        const node = h("div.sm-sheet-title", null, h("span.sm-sheet-title-icon", null, iconNode),
            h("div", null, h("h1", null, name), line));
        if (guide) node.append(guide);
        node.setSub = (text) => { line.textContent = text || ""; };
        return node;
    }

    function open(ws, options) {
        const o = options || {};
        const { h } = window.ScimapDom;
        // One sheet in place of another (the Automatic graph into the builder): the new one keeps the old one's
        // history entry (a history.back() now would land after the pushState below and take the new entry with
        // it), and only its contents change.
        // A sheet still on its way out (Done, then a click on the step at once) is not replaced: it is
        // finished now, and this one opens as any first sheet does.
        if (current && current.closing) current.close({ instant: true });
        const replacing = !!current;
        let inherited = false;
        if (current) {
            inherited = current.pushed;
            current.pushed = false;
            current.close({ instant: true });
        }
        // A notebook drawn again since `ws` was handed out has a new root: the sheet goes on the one on screen.
        const root = (ws && ws.root && ws.root.isConnected ? ws.root : null) || document.querySelector("#sm_workspace") || document.body;
        const body = root.querySelector(".sm-body");
        const top = headerBottom(root);
        const opener = document.activeElement;
        const from = RM.matches || replacing ? null : clipOf(o.origin, top);

        const head = h("header.sm-sheet-head", null, ...(o.head || []));
        const inner = o.body || h("div");
        const el = h("section.sm-sheet" + (o.cls ? "." + o.cls.split(/\s+/).join(".") : ""),
            { role: "dialog", "aria-modal": "true", "aria-label": o.label || "Sheet", style: { top: top + "px" } }, head, inner);
        const scrim = h("div.sm-sheet-scrim", { style: { top: top + "px" } });
        root.append(scrim, el);
        // A body kept between opens (the builder's) must not carry the last close's fade (fill: forwards): it
        // left the builder blank on its next open. Read only now it is in the document: out of it (where the
        // builder keeps its body between opens) getAnimations() finds nothing, though the fade is still there.
        clearFades(inner);
        if (body) body.inert = true;

        const s = { el, head, body: inner, grew: !!from, pushed: false, closing: false, closed: false, close, finish: null };
        current = s;
        if (inherited) s.pushed = true;
        else {
            try {
                window.history.pushState(Object.assign({}, window.history.state || {}, { smSheet: true }), "");
                s.pushed = true;
            } catch (error) { /* no history here (a sandboxed frame): Back simply does not close it */ }
        }

        // -- in -------------------------------------------------------------------------------------------------
        if (o.instant) {
            // Put back as it was (the way back from the viewer): already there, no entrance.
        } else if (RM.matches) {
            anim(el, [{ opacity: 0 }, { opacity: 1 }], { duration: 120 });
            if (!replacing) anim(scrim, [{ opacity: 0 }, { opacity: 1 }], { duration: 120 });
        } else if (replacing) {
            anim(head, [{ opacity: 0 }, { opacity: 1 }], { duration: 200, easing: EASE_OUT });
            anim(inner, [{ opacity: 0 }, { opacity: 1 }], { duration: 260, delay: 60, easing: EASE_OUT, fill: "backwards" });
        } else {
            anim(scrim, [{ opacity: 0 }, { opacity: 1 }], { duration: 320, easing: EASE_OUT });
            if (from) {
                const desk = getComputedStyle(el).backgroundColor;
                anim(el, [{ clipPath: from.clip, backgroundColor: from.bg, boxShadow: "none" },
                    { clipPath: FULL, backgroundColor: desk, boxShadow: "none" }], { duration: 460, easing: GROW });
                anim(head, [{ opacity: 0 }, { opacity: 1 }], { duration: 200, delay: 160, easing: EASE_OUT, fill: "backwards" });
                anim(inner, [{ opacity: 0 }, { opacity: 1 }], { duration: 260, delay: 200, easing: EASE_OUT, fill: "backwards" });
            } else {
                anim(el, [{ opacity: 0, transform: "translateY(18px)" }, { opacity: 1, transform: "none" }],
                    { duration: 220, easing: "cubic-bezier(0.2, 0, 0, 1)" });
            }
        }
        // A held animation must never leave the sheet clipped or its contents hidden.
        setTimeout(() => {
            if (current !== s || s.closing) return;
            [el, scrim, head, inner].forEach((x) => x.getAnimations().forEach((a) => { try { a.finish(); } catch (error) { /* infinite */ } }));
        }, 700);

        // -- focus, Tab, Escape ---------------------------------------------------------------------------------
        const first = o.focus || focusables(inner)[0] || focusables(head).pop();
        if (first && first.focus) first.focus({ preventScroll: true });

        const onKey = (e) => {
            // A guide's card over the sheet has the keys: Escape closes the card, not both.
            if (s.closing || document.querySelector("dialog[open]")) return;
            if (e.key === "Tab") {
                if (!el.contains(document.activeElement) && document.activeElement !== document.body) return;   // a popover's own
                const list = focusables(el);
                if (!list.length) return;
                const i = list.indexOf(document.activeElement);
                if (e.shiftKey && (i <= 0)) { e.preventDefault(); list[list.length - 1].focus(); }
                else if (!e.shiftKey && (i === list.length - 1 || i < 0)) { e.preventDefault(); list[0].focus(); }
                return;
            }
            if (e.key !== "Escape" || e.defaultPrevented) return;
            // A popover, a menu, a dialog or a map in full screen over the sheet answers Escape first.
            if (document.querySelector(".sm-ui-pop, .sm-dialog, .sm-ctb-pop, .sm-menu, .sm-vpick, .sm-emb.is-full")) return;
            if (o.onEscape && o.onEscape(e)) return;
            e.preventDefault();
            e.stopPropagation();
            close();
        };
        document.addEventListener("keydown", onKey, true);
        const onResize = () => {
            const t = headerBottom(root);
            el.style.top = t + "px";
            scrim.style.top = t + "px";
        };
        window.addEventListener("resize", onResize);

        // -- out ------------------------------------------------------------------------------------------------
        function close(how) {
            if (s.closed) return;
            // Already closing: an instant close (the page going, another sheet opening) finishes it now.
            if (s.closing) { if (how && how.instant && s.finish) s.finish(); return; }
            s.closing = true;
            document.removeEventListener("keydown", onKey, true);
            window.removeEventListener("resize", onResize);
            if (window.ScimapUi && window.ScimapUi.close) window.ScimapUi.close();
            if (o.onClose) {
                try { o.onClose(); } catch (error) { console.error(error); }
            }
            if (s.pushed && how && how.leaving) {
                // Closed to leave the page (a link to the viewer): Back there returns to the notebook, so the
                // entry stays, without its mark; a history.back() here would land after the page's own push.
                s.pushed = false;
                try {
                    const state = Object.assign({}, window.history.state || {});
                    delete state.smSheet;
                    window.history.replaceState(state, "");
                } catch (error) { /* no history here */ }
            } else if (s.pushed) {
                s.pushed = false;
                swallow += 1;
                try { window.history.back(); } catch (error) { swallow -= 1; }
            }
            const done = () => {
                if (s.closed) return;
                s.closed = true;
                // Cancelled, not left filled: a node moved into the next sheet would stay faded out. By reference,
                // so it holds when the sheet was taken out of the document before its fade ended.
                [el, scrim, head, inner].forEach(clearFades);
                el.remove();
                scrim.remove();
                // Another sheet opened since this one began to close owns the page now: its inert body and its focus.
                const other = current && current !== s;
                if (!other) {
                    if (body) body.inert = false;
                    // The page may have been drawn again under the sheet (it is kept over the new one): that body too.
                    const now = root.querySelector(".sm-body");
                    if (now && now !== body) now.inert = false;
                }
                if (current === s) current = null;
                const back = other ? null : opener && opener.isConnected && !el.contains(opener) ? opener : (o.returnFocus && o.returnFocus());
                if (back && back.focus) back.focus({ preventScroll: true });
                if (o.onClosed) {
                    try { o.onClosed(); } catch (error) { console.error(error); }
                }
            };
            s.finish = done;
            if ((how && how.instant) || !el.animate) { done(); return; }
            el.getAnimations().forEach((a) => a.cancel());
            if (RM.matches) {
                const a = anim(el, [{ opacity: 1 }, { opacity: 0 }], { duration: 120, fill: "forwards" });
                anim(scrim, [{ opacity: 1 }, { opacity: 0 }], { duration: 120, fill: "forwards" });
                after(a, 120, done);
                return;
            }
            const target = o.closeTo ? o.closeTo() : null;
            // Under the sheet, so the notebook never visibly jumps.
            if (target && target.scrollIntoView) target.scrollIntoView({ block: "nearest" });
            const to = clipOf(target, top);
            anim(head, [{ opacity: 1 }, { opacity: 0 }], { duration: 110, easing: EASE_IN, fill: "forwards" });
            anim(inner, [{ opacity: 1 }, { opacity: 0 }], { duration: 110, easing: EASE_IN, fill: "forwards" });
            anim(scrim, [{ opacity: 1 }, { opacity: 0 }], { duration: 340, easing: EASE_IN, fill: "forwards" });
            let a, ms;
            if (to) {
                // The contents go first, then the sheet runs back into the step's box and fades onto what is there.
                ms = 380;
                const desk = getComputedStyle(el).backgroundColor;
                a = anim(el, [
                    { clipPath: FULL, backgroundColor: desk, boxShadow: "none", opacity: 1, easing: SHRINK },
                    { clipPath: to.clip, backgroundColor: to.bg, boxShadow: "none", opacity: 1, offset: 0.8, easing: "linear" },
                    { clipPath: to.clip, backgroundColor: to.bg, boxShadow: "none", opacity: 0 }],
                { duration: ms, easing: "linear", fill: "forwards" });
            } else {
                ms = 200;
                a = anim(el, [{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translateY(12px)" }],
                    { duration: ms, easing: EASE_IN, fill: "forwards" });
            }
            after(a, ms, done);
        }

        return s;
    }

    return { open, title, get current() { return current; } };
})();

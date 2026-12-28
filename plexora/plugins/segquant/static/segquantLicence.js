/* Segment & Quantify: Add a SCIMAP Pro license.
 *
 * The same three ways the Analyze page offers (scimapWorkspace.js
 * licenceDialog), against the same routes: sign in with the BioCognia
 * account, paste a key, or choose a .bioc file. One licence serves both
 * plugins. Drawn in the Models window's frame (.sq-modal).
 */
(function () {
    "use strict";

    const P = () => window.SegquantPages;

    function open(c, { onDone } = {}) {
        const { h, icon } = P();
        const lic = c.state.status?.licence || {};
        const root = h("div", { class: "sq-modal-backdrop", role: "presentation" });
        const onKey = (e) => { if (e.key === "Escape") close(); };
        let stopped = false;
        function close() {
            stopped = true;
            document.removeEventListener("keydown", onKey);
            root.remove();
        }
        root.addEventListener("click", (e) => { if (e.target === root) close(); });
        document.addEventListener("keydown", onKey);

        const message = h("p", { class: "sq-note is-warn", hidden: true });
        const fail = (error) => { message.textContent = error.message; message.hidden = false; };
        const succeed = (state) => {
            close();
            if (onDone) onDone(state);
        };

        const key = h("input", { class: "plx-panel-field sq-licence-key", type: "text", spellcheck: "false",
            placeholder: "BIOC-XXXX-XXXX-XXXX-XXXX", "aria-label": "License key" });
        const file = h("input", { type: "file", accept: ".bioc,.txt", hidden: true });
        file.addEventListener("change", async () => {
            if (!file.files[0]) return;
            try { succeed((await c.api.licence.install(file.files[0])).licence); } catch (error) { fail(error); }
        });

        const connect = h("div", { class: "sq-licence-way" });
        const drawConnect = () => connect.replaceChildren(
            h("div", { class: "sq-licence-text" },
                h("strong", { text: "Sign in with your BioCognia account" }),
                h("span", { class: "sq-note", text: "Opens your browser and finds the seat your account holds." })),
            h("button", { type: "button", class: "sq-button is-primary", onclick: async () => {
                try {
                    const started = await c.api.licence.connect();
                    window.open(started.verify_url, "_blank", "noopener");
                    connect.replaceChildren(
                        h("div", { class: "sq-licence-text" },
                            h("strong", { text: "Approve this code in your browser" }),
                            h("span", { class: "sq-note", text: "Waiting for the approval…" })),
                        h("code", { class: "sq-licence-code", text: started.code }));
                    const poll = async () => {
                        if (stopped) return;
                        try {
                            const answer = await c.api.licence.connectPoll(started.code);
                            if (answer.pending) setTimeout(poll, (answer.retry_after || started.interval) * 1000);
                            else succeed(answer.license);
                        } catch (error) { fail(error); drawConnect(); }
                    };
                    setTimeout(poll, started.interval * 1000);
                } catch (error) { fail(error); }
            } }, "Connect this computer"));
        drawConnect();

        root.appendChild(h("div", { class: "sq-modal sq-licence", role: "dialog", "aria-modal": "true", "aria-label": "Add a SCIMAP Pro license" },
            h("header", { class: "sq-mm-head" },
                h("div", {},
                    h("h2", { text: "Add a SCIMAP Pro license" }),
                    h("p", { class: "sq-meta", text: "Any one of these. Segment & Quantify and Analyze unlock at once." })),
                h("button", { type: "button", class: "sq-icon-button", "aria-label": "Close", title: "Close (Esc)", onclick: close }, icon("xmark"))),
            h("div", { class: "sq-licence-body" },
                connect,
                h("div", { class: "sq-rule", role: "presentation" }),
                h("div", { class: "sq-licence-way is-column" },
                    h("strong", { text: "Paste a license key" }),
                    h("div", { class: "sq-licence-row" }, key,
                        h("button", { type: "button", class: "sq-button", onclick: async () => {
                            try { succeed((await c.api.licence.activate(key.value)).licence); } catch (error) { fail(error); }
                        } }, "Activate")),
                    h("span", { class: "sq-note", text: "From your account's Licenses page or your seat email." })),
                h("div", { class: "sq-rule", role: "presentation" }),
                h("div", { class: "sq-licence-way" },
                    h("div", { class: "sq-licence-text" },
                        h("strong", { text: "Use a license file" }),
                        h("span", { class: "sq-note", text: "Offline: choose the .bioc file." })),
                    h("button", { type: "button", class: "sq-button", onclick: () => file.click() }, "Choose file…"), file),
                message),
            h("footer", { class: "sq-licence-foot" },
                h("span", { class: "sq-note", text: "The license stays on this computer, never in projects, exports or logs." }),
                lic.purchase_url ? h("a", { class: "sq-action", href: lic.purchase_url, target: "_blank", rel: "noopener",
                    onclick: () => window.PlexoraPro?.tell?.("checkout") }, "Purchase license") : null)));
        document.body.appendChild(root);
        setTimeout(() => key.focus(), 0);
    }

    window.SegquantLicence = { open };
})();

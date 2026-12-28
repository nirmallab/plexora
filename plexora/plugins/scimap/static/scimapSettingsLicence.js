/**
 * scimapSettingsLicence.js -- SCIMAP Pro's licence card on Plexora's Settings.
 *
 * SCIMAP Pro is a separate product with its own seat, which Single-cell
 * analysis needs (owner, 2026-12-17: manage it beside Plexora's, not only
 * inside the notebook). Core's Settings names no plugin: it loads this file
 * (Plugin.settings_scripts) and leaves #settings_license_products to it. The
 * card uses core's licence-card classes (.license-plan .license-product,
 * settings.css) and reads this plugin's own routes (server/licence.py), never
 * Plexora's licence. It is drawn only when SCIMAP Pro is installed. Plexora's
 * Connect can save a SCIMAP Pro certificate too, so the card reads again
 * whenever Plexora's own card is drawn ("plexora:license-drawn") and when the
 * window comes back. Desktop and terminal only: the website runs no SCIMAP Pro
 * (the plugin lists no Settings script there).
 */
(function () {
    "use strict";

    const ROUTES = {
        status: "plugins/scimap/api/status",
        activate: "plugins/scimap/api/licence/activate",
        check: "plugins/scimap/api/licence/check",
        remove: "plugins/scimap/api/licence/remove",
        install: "plugins/scimap/api/licence/install",
    };

    //: tier -> [plan, status chip, card tone]
    const TIERS = {
        licensed: ["Licensed", "", "pro"],
        trial: ["Trial", "Trial", "pro"],
        grace: ["Licensed", "Renew soon", "warn"],
        expired: ["Not licensed", "Ended", "lapsed"],
        invalid: ["Not licensed", "Could not be verified", "lapsed"],
        unverifiable: ["Not licensed", "Needs a check online", "warn"],
        starter: ["Not licensed", "", "free"],
    };

    const NOTES_UNLICENSED = "A separate product with its own licence, which Single-cell analysis needs. "
        + "Connecting this device above also adds a SCIMAP Pro seat your account holds.";

    // Static markup only: nothing from the server is written into it as HTML.
    const CARD = `
        <div class="license-plan-head">
            <span class="license-seal" aria-hidden="true">
                <span class="fas fa-chart-simple"></span>
            </span>
            <div class="license-plan-name">
                <span class="license-plan-caption">SCIMAP Pro (Single-cell analysis)</span>
                <span class="license-plan-title">
                    <span data-part="plan">Not licensed</span>
                    <span class="license-status" data-part="status" hidden></span>
                </span>
            </div>
            <div class="license-plan-actions">
                <button type="button" class="license-quiet-button" data-part="check">
                    <span class="fas fa-rotate" aria-hidden="true"></span>Check Now
                </button>
                <button type="button" class="license-quiet-button is-danger" data-part="remove" hidden>Remove Licence</button>
            </div>
        </div>
        <dl class="license-facts" data-part="facts" hidden></dl>
        <p class="license-notes" data-part="notes"></p>
        <div class="license-product-add" data-part="add">
            <div class="license-key-field">
                <span class="fas fa-key" aria-hidden="true"></span>
                <input type="text" class="license-input license-input-key" data-part="key"
                       placeholder="BIOC-XXXX-XXXX-XXXX-XXXX" autocomplete="off"
                       spellcheck="false" aria-label="SCIMAP Pro licence key">
            </div>
            <button type="button" class="btn btn-primary license-go" data-part="activate">Activate</button>
            <label class="license-quiet-button license-product-file">
                <span class="fas fa-file-arrow-up" aria-hidden="true"></span>Licence file
                <input type="file" accept=".bioc,.txt" data-part="file" hidden>
            </label>
            <a class="license-quiet-button" data-part="trial"
               href="https://account.biocognia.com/start?product=scimappro"
               target="_blank" rel="noopener">Start a 30-day trial</a>
        </div>
        <p class="license-error" role="alert" data-part="error" hidden></p>`;

    function url(path) {
        return typeof window.plexoraUrl === "function" ? window.plexoraUrl(path) : `/${path}`;
    }

    function readJson(response) {
        return response.json()
            .catch(() => ({ error: "The server sent a reply that could not be read." }))
            .then((body) => Object.assign({ status: response.status, ok: response.ok }, body));
    }

    function show(node, visible) {
        if (node) node.hidden = !visible;
    }

    function text(node, value) {
        if (node) node.textContent = value == null ? "" : String(value);
    }

    function day(seconds) {
        return seconds ? new Date(seconds * 1000).toLocaleDateString() : "";
    }

    //: "scimappro.pro" -> "Pro": a plan is named after its product, which the card's caption already says.
    function planName(plan) {
        const name = String(plan).split(".").pop();
        return name.charAt(0).toUpperCase() + name.slice(1);
    }

    function LicenceCard(slot) {
        this.slot = slot;
        this.busy = false;
        this.card = document.createElement("div");
        this.card.className = "license-plan license-product";
        this.card.id = "settings_scimap_card";
        this.card.dataset.tone = "free";
        this.card.hidden = true;
        this.card.innerHTML = CARD;
        text(this.part("notes"), NOTES_UNLICENSED);
        slot.appendChild(this.card);
    }

    LicenceCard.prototype.part = function (name) {
        return this.card.querySelector(`[data-part="${name}"]`);
    };

    LicenceCard.prototype.start = function () {
        this.part("activate").addEventListener("click", () => {
            this.act(ROUTES.activate, { credential: this.part("key").value.trim() });
        });
        this.part("key").addEventListener("keydown", (event) => {
            if (event.key === "Enter") { event.preventDefault(); this.part("activate").click(); }
        });
        this.part("trial").addEventListener("click", () => window.PlexoraPro?.tell?.("checkout"));
        this.part("check").addEventListener("click", () => this.act(ROUTES.check, {}));
        this.part("remove").addEventListener("click", () => {
            const go = window.confirm("Remove the SCIMAP Pro licence from this computer? "
                + "Your seat is kept; the licence can be added again. Plexora's own licence is not affected.");
            if (go) this.act(ROUTES.remove, {});
        });
        this.part("file").addEventListener("change", (event) => this.upload(event.target));
        this.reload = () => this.load();
        window.addEventListener("focus", this.reload);
        document.addEventListener("plexora:license-drawn", this.reload);
        this.load();
    };

    LicenceCard.prototype.stop = function () {
        window.removeEventListener("focus", this.reload);
        document.removeEventListener("plexora:license-drawn", this.reload);
        this.card.remove();
    };

    LicenceCard.prototype.load = async function () {
        if (this.busy) return;
        let answer;
        try { answer = await fetch(url(ROUTES.status)).then(readJson); } catch (_) { return; }
        const status = answer && answer.success ? answer.status : null;
        // The plugin's routes refused, or SCIMAP Pro is not installed: there is no licence of it to manage here.
        if (!status || !status.install || !status.install.installed) { show(this.card, false); return; }
        this.draw(status.licence);
    };

    LicenceCard.prototype.act = async function (path, body) {
        if (this.busy) return;
        this.busy = true;
        this.error("");
        try {
            const answer = await fetch(url(path), {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(body || {}),
            }).then(readJson);
            if (!answer.ok || answer.success === false) { this.error(answer.message || answer.error || "That did not work."); return; }
            if (answer.licence) this.draw(answer.licence, path === ROUTES.check ? "checked" : "");
            if (answer.licence && answer.licence.licensed) this.part("key").value = "";
        } catch (_) {
            this.error("Plexora could not be reached.");
        } finally {
            this.busy = false;
        }
    };

    LicenceCard.prototype.upload = async function (input) {
        const file = input.files && input.files[0];
        if (!file || this.busy) return;
        this.busy = true;
        this.error("");
        try {
            const form = new FormData();
            form.append("file", file);
            const answer = await fetch(url(ROUTES.install), { method: "POST", body: form }).then(readJson);
            if (!answer.ok || answer.success === false) this.error(answer.message || answer.error || "That file could not be used.");
            else if (answer.licence) this.draw(answer.licence);
        } catch (_) {
            this.error("Plexora could not be reached.");
        } finally {
            this.busy = false;
            input.value = "";
        }
    };

    LicenceCard.prototype.error = function (message) {
        const box = this.part("error");
        text(box, message);
        show(box, Boolean(message));
    };

    LicenceCard.prototype.draw = function (lic, outcome) {
        if (!lic) return;
        const [plan, status, tone] = TIERS[lic.tier] || TIERS.starter;
        this.card.dataset.tone = tone;
        text(this.part("plan"), lic.licensed && lic.plan ? planName(lic.plan) : plan);
        const chip = this.part("status");
        text(chip, status);
        show(chip, Boolean(status));
        const facts = [];
        const until = Number(lic.expires_at) || 0;
        if (lic.licensed && until) facts.push([lic.tier === "trial" ? "Trial ends" : "Valid until", day(until)]);
        if (lic.tier === "grace" && lic.grace_until) facts.push(["Analysis stops", day(lic.grace_until)]);
        if (lic.licensed && lic.limits) {
            facts.push(["Cells per analysis", lic.limits.max_cells ? Number(lic.limits.max_cells).toLocaleString() : "No limit"]);
        }
        const list = this.part("facts");
        list.replaceChildren(...facts.map(([label, value]) => {
            const row = document.createElement("div");
            const dt = document.createElement("dt");
            const dd = document.createElement("dd");
            dt.textContent = label;
            dd.textContent = value;
            row.append(dt, dd);
            return row;
        }));
        show(list, facts.length > 0);
        text(this.part("notes"), lic.licensed
            ? (outcome === "checked" ? "Checked: all good. " : "") + "Single-cell analysis is unlocked on this computer."
            : NOTES_UNLICENSED);
        show(this.part("add"), !lic.licensed);
        show(this.part("remove"), Boolean(lic.licensed || ["expired", "invalid", "unverifiable"].includes(lic.tier)));
        if (lic.trial_url) this.part("trial").href = lic.trial_url;
        show(this.card, true);
    };

    function mount() {
        const slot = document.getElementById("settings_license_products");
        if (!slot) return null;   // not the Settings page
        const card = new LicenceCard(slot);
        card.start();
        return () => card.stop();
    }

    if (window.PlexoraPage && typeof window.PlexoraPage.register === "function") {
        window.PlexoraPage.register(mount);
    } else if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", mount);
    } else {
        mount();
    }
}());

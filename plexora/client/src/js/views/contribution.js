/**
 * contribution.js -- the Research contribution section of the project edit page.
 *
 * On the page only when the organisation has accepted the terms and no policy
 * says no, or when an earlier contribution can still be withdrawn: then only
 * the list is there (project_routes.edit_project_page). Each step waits for a press: nothing is previewed, allowed or
 * sent by opening the page. What is shown comes from the file that Send sends
 * (plexora/contribution/bundle.py), and Send names it by its digest, so another
 * one cannot take its place.
 */
(function () {
    const root = document.getElementById("contribution");
    if (!root) return;
    const at = (name) => root.querySelector(`[data-part="${name}"]`);
    const base = `project/${encodeURIComponent(root.dataset.project)}/contribution`;
    const NOTES = {
        no_image: "No image crops: this project has no image.",
        volume: "No image crops: they are not taken from stacks or time series.",
        brightfield: "No image crops: they are not taken from brightfield images.",
        image_too_small: "No image crops: the image is too small.",
        limit_reached: "No image crops: the limit for this image has been reached.",
        nothing_corrected: "No image crops: they are taken around corrected results only.",
    };
    // Without the terms the page holds the list of what was sent and nothing else.
    const offered = Boolean(at("preview-button"));
    let shown = null;

    async function ask(path, body) {
        const response = await fetch(plexoraUrl(path ? `${base}/${path}` : base), body === undefined ? {} : {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
        });
        const answer = await response.json().catch(() => ({}));
        if (!response.ok || !answer.success) throw new Error(answer.error || "That did not work. Try again.");
        return answer;
    }

    function plural(n, word) {
        return `${n} ${word}${n === 1 ? "" : "s"}`;
    }

    function size(bytes) {
        return bytes < 1e6 ? `${Math.max(1, Math.round(bytes / 1000))} KB` : `${(bytes / 1e6).toFixed(1)} MB`;
    }

    function said(counts) {
        return [plural(counts.decisions, "decision"), plural(counts.histograms, "histogram"),
            plural(counts.crops, "image crop"), plural(counts.masks, "mask")].join(", ");
    }

    function make(tag, text, className) {
        const node = document.createElement(tag);
        if (text !== undefined) node.textContent = text;
        if (className) node.className = className;
        return node;
    }

    function table(mount, rows) {
        const body = make("table");
        rows.forEach((cells) => {
            const line = make("tr");
            cells.forEach((cell) => line.appendChild(make("td", cell)));
            body.appendChild(line);
        });
        mount.replaceChildren(body);
    }

    function value(kept) {
        if (kept === null || kept === undefined) return "–";
        return [].concat(kept).map((v) => String(Number(Number(v).toPrecision(4)))).join(" to ");
    }

    function marker(id) {
        return id === "none" ? "–" : id === "unrecognised" ? "unrecognised" : id.replace(/^m:/, "");
    }

    function showPreview(preview) {
        shown = preview;
        at("preview").hidden = !preview;
        if (!preview) return;
        at("counts").textContent = `${said(preview.counts)}. ${size(preview.bytes)}.`;
        const thumbs = at("thumbs");
        thumbs.replaceChildren(...preview.thumbnails.map((thumb) => {
            const figure = make("figure");
            const image = make("img");
            image.src = thumb.src;
            const channels = thumb.channels.map(marker).join(", ");
            image.alt = `Image crop, ${channels}`;
            figure.append(image, make("figcaption", channels));
            return figure;
        }));
        thumbs.hidden = !preview.thumbnails.length;
        at("note").textContent = NOTES[preview.note] || "";
        at("note").hidden = !NOTES[preview.note];
        table(at("decisions"), preview.decisions.map((d) => [
            d.algorithm, marker(d.marker), d.outcome, `${value(d.suggested)} → ${value(d.kept)}`]));
        at("files-title").textContent = plural(preview.contents.length, "file");
        table(at("files"), preview.contents.map((f) => [f.name, size(f.bytes)]));
        at("copy").href = plexoraUrl(`${base}/bundle?sha256=${preview.sha256}`);
    }

    function render(state) {
        if (offered) {
            at("clinical").checked = state.clinical;
            at("preview-button").disabled = state.clinical;
            at("enabled").checked = state.enabled;
            at("send").disabled = !state.enabled;
        }
        const sent = at("sent");
        sent.replaceChildren(...state.sent.map((entry) => {
            const line = make("li");
            const day = new Date(entry.at * 1000).toLocaleDateString(undefined,
                { day: "numeric", month: "short", year: "numeric" });
            const words = { withdrawn: "withdrawn", unfinished: "not finished" }[entry.status];
            line.appendChild(make("span", `${day}: ${said(entry.counts)}${words ? ` (${words})` : ""}`));
            if (entry.status !== "withdrawn") {
                const button = make("button", "Withdraw", "browse-button");
                button.type = "button";
                button.addEventListener("click", () => withdraw(entry, button));
                line.appendChild(button);
            }
            return line;
        }));
        sent.hidden = !state.sent.length;
    }

    /** One step at a time: the button waits, and a refusal is said under it. */
    async function step(control, work) {
        const error = at("error");
        error.hidden = true;
        control.disabled = true;
        try {
            await work();
        } catch (failure) {
            error.textContent = failure.message;
            error.hidden = false;
        }
        control.disabled = false;
        // What stands now, whatever happened.
        try {
            render(await ask(""));
        } catch (_) {
            root.hidden = true;
        }
    }

    async function withdraw(entry, button) {
        const sure = await PlexoraConfirm.ask({
            title: "Withdraw this contribution?",
            body: "It is deleted from the service and left out of future training.",
            confirm: "Withdraw", danger: true,
        });
        if (sure) step(button, () => ask(`${encodeURIComponent(entry.id)}/withdraw`, {}));
    }

    if (!offered) {
        ask("").then(render).catch(() => { root.hidden = true; });
        return;
    }

    at("clinical").addEventListener("change", (event) => step(event.target, async () => {
        showPreview(null);
        await ask("clinical", { clinical: event.target.checked });
    }));
    at("preview-button").addEventListener("click", (event) => {
        const button = event.currentTarget;
        const label = button.textContent;
        button.textContent = "Preparing…";
        step(button, async () => {
            showPreview(null);
            showPreview((await ask("preview", {})).preview);
        }).finally(() => { button.textContent = label; });
    });
    at("enabled").addEventListener("change", (event) => step(event.target,
        () => ask("enabled", { enabled: event.target.checked, sha256: shown && shown.sha256 })));
    at("send").addEventListener("click", (event) => {
        const button = event.currentTarget;
        button.textContent = "Sending…";
        step(button, async () => {
            await ask("send", { sha256: shown && shown.sha256 });
            showPreview(null);
        }).finally(() => { button.textContent = "Send"; });
    });

    step(at("preview-button"), async () => {});
}());

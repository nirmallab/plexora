/* Segment & Quantify: the plugin's routes, as promises.
 *
 * Every URL goes through ctx.url so Plexora behind a proxy still works. A
 * failed request rejects with an Error carrying the server's `error`,
 * `kind` and HTTP status, which the pages show as they are.
 */
(function () {
    "use strict";

    function SegquantApi(ctx) {
        const base = (path) => ctx.url(`plugins/segquant/${path}`);
        const ds = () => encodeURIComponent(ctx.datasource);

        async function answer(response) {
            let data = null;
            try { data = await response.json(); } catch (_) { data = null; }
            if (!response.ok || data?.success === false) {
                const error = new Error(data?.message || data?.error || `${response.status} ${response.statusText}`);
                error.status = response.status;
                error.data = data;
                throw error;
            }
            return data;
        }

        async function scimap(method, path, body) {
            return answer(await fetch(ctx.url(`plugins/scimap/api/${path}`), {
                method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) }));
        }

        async function send(method, path, body) {
            const init = { method, headers: {} };
            if (body !== undefined) {
                init.headers["Content-Type"] = "application/json";
                init.body = JSON.stringify({ datasource: ctx.datasource, ...body });
            }
            const response = await fetch(base(path), init);
            let data = null;
            try { data = await response.json(); } catch (_) { data = null; }
            if (!response.ok) {
                const error = new Error(data?.error || `${response.status} ${response.statusText}`);
                error.kind = data?.kind || null;
                error.status = response.status;
                error.data = data;
                throw error;
            }
            return data;
        }

        return {
            status: () => send("GET", "api/status"),
            project: () => send("GET", `api/project?datasource=${ds()}`),
            models: (refresh = false) => send("GET", `api/models${refresh ? "?refresh=1" : ""}`),
            modelAction: (op, body) => send("POST", `api/models/${op}`, body),
            getModel: (body) => send("POST", "api/models/get", body),
            getModelState: () => send("GET", "api/models/get"),
            cancelGetModel: () => send("POST", "api/models/get/cancel", {}),
            recommend: (model) => send("POST", "api/recommend", { model }),
            preview: (body) => send("POST", "api/preview", body),
            cancelPreview: () => send("POST", "api/preview/cancel", {}),
            activeBatch: () => send("GET", `api/batches?datasource=${ds()}`),
            previewUrl: (key, show) => `${base(`api/preview/${key}/outlines.png`)}?datasource=${ds()}${show ? `&show=${show}` : ""}`,
            optimise: (body) => send("POST", "api/optimise", body),
            optimiseProgress: () => send("GET", `api/optimise/progress?datasource=${ds()}`),
            optimiseCancel: () => send("POST", "api/optimise/cancel", {}),
            optimiseStainUrl: (stamp) => `${base("api/optimise/stain.png")}?datasource=${ds()}&t=${stamp || ""}`,
            outputs: (folder, name, tableOnly = false) => send("POST", "api/outputs", { folder: folder || null, name: name || null, tableOnly }),
            batch: (id) => send("GET", `api/batches/${encodeURIComponent(id)}`),
            cancelBatch: (id) => send("POST", `api/batches/${encodeURIComponent(id)}/cancel`, {}),
            run: (body) => send("POST", "api/run", body),
            measure: (body) => send("POST", "api/measure", body),
            maskCheck: (path) => send("POST", "api/mask_check", { path }),
            datasetMasks: () => send("GET", `api/dataset_masks?datasource=${ds()}`),
            jobs: () => send("GET", `api/jobs?datasource=${ds()}`),
            job: (id) => send("GET", `api/jobs/${encodeURIComponent(id)}`),
            cancel: (id) => send("POST", `api/jobs/${encodeURIComponent(id)}/cancel`, {}),
            use: (id) => send("POST", `api/jobs/${encodeURIComponent(id)}/use`, {}),
            settings: () => send("GET", "api/settings"),
            setup: () => send("GET", "api/setup"),
            startSetup: () => send("POST", "api/setup", {}),
            cancelSetup: () => send("POST", "api/setup/cancel", {}),
            // SCIMAP Pro's licence is one for Analyze and Segment & Quantify:
            // the Analyze plugin's routes add it (plugins/scimap/server/licence.py).
            licence: {
                activate: (credential) => scimap("POST", "licence/activate", { credential }),
                connect: () => scimap("POST", "licence/connect", {}),
                connectPoll: (code) => scimap("POST", "licence/connect/poll", { code }),
                install: async (file) => {
                    const form = new FormData();
                    form.append("file", file);
                    return answer(await fetch(ctx.url("plugins/scimap/api/licence/install"), { method: "POST", body: form }));
                },
            },
        };
    }

    window.SegquantApi = SegquantApi;
})();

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
            recommend: (model) => send("POST", "api/recommend", { model }),
            preview: (body) => send("POST", "api/preview", body),
            previewUrl: (key, show) => `${base(`api/preview/${key}/outlines.png`)}?datasource=${ds()}${show ? `&show=${show}` : ""}`,
            outputs: (folder) => send("POST", "api/outputs", { folder: folder || null }),
            run: (body) => send("POST", "api/run", body),
            jobs: () => send("GET", `api/jobs?datasource=${ds()}`),
            job: (id) => send("GET", `api/jobs/${encodeURIComponent(id)}`),
            cancel: (id) => send("POST", `api/jobs/${encodeURIComponent(id)}/cancel`, {}),
            use: (id) => send("POST", `api/jobs/${encodeURIComponent(id)}/use`, {}),
            settings: () => send("GET", "api/settings"),
        };
    }

    window.SegquantApi = SegquantApi;
})();

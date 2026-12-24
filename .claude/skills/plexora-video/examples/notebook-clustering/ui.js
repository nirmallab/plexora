// Shared by every app take of "Cell types by clustering" (stage_take.sh puts it in front of each take's storyboard):
// the targets in the notebook (Batch correction, Clustering, Name groups, UMAP) and in the viewer, the HUD, and
// small helpers. A target is a selector, or a function returning an element or a page point.

// the first VISIBLE element matching a selector, optionally holding some text
const vis = (sel, text) => () => [...document.querySelectorAll(sel)]
  .find((e) => e.offsetParent !== null && e.getBoundingClientRect().width > 0
    && (!text || (text instanceof RegExp ? text.test(e.textContent.trim()) : e.textContent.trim().includes(text))));
const step = (title) => () => [...document.querySelectorAll(".sm-cell[data-cell]")].filter((c) => c.querySelector(".sm-cell-title")?.textContent.trim() === title).pop();
const within = (title, sel, text) => () => { const c = step(title)(); return c && [...c.querySelectorAll(sel)].find((e) => e.offsetParent && (!text || (text instanceof RegExp ? text.test(e.textContent.trim()) : e.textContent.trim().includes(text)))); };
const BATCH = "Batch correction", CLUSTER = "Clustering", NAME = "Name groups";

const UI = {
  tool: (id) => `[data-guide="tool:${id}"]`,
  main: ".sm-main",
  // Clustering's suggested names: a cluster's row, and one cell of it (0 cluster, 1 name, 2 markers, 3 cells, 4 images, 5 stable)
  sug: (n) => () => [...document.querySelectorAll(".sm-names-cols tr")].find((r) => r.offsetParent && r.cells[0]?.textContent.trim() === String(n)),
  sugCell: (n, k, inner) => () => { const c = UI.sug(n)()?.cells[k]; return inner ? c?.querySelector(inner) || c : c; },
  sugHead: (k) => () => [...document.querySelectorAll(".sm-names-cols tr")].find((r) => r.offsetParent && r.cells[0]?.textContent.trim() === "Cluster")?.cells[k],
  // a marker in the Markers menu; a step's Resolution slider at a value
  marker: (m) => () => [...document.querySelectorAll(".sm-ui-opt-name")].find((e) => e.offsetParent && e.textContent.trim() === m),
  slider: (title, value) => () => {
    const i = step(title)()?.querySelector("input[type=range]"), r = i.getBoundingClientRect(), f = (value - +i.min) / (+i.max - +i.min);
    return [r.left + 7 + f * (r.width - 14), r.top + r.height / 2];
  },
  // a whole column of the suggested names (its left or right half of the table), as an element a ring can go round
  sugCol: (k, right) => () => {
    const heads = [...document.querySelectorAll(".sm-names-cols tr")].filter((r) => r.offsetParent && r.cells[0]?.textContent.trim() === "Cluster");
    const h = heads[right ? 1 : 0], table = h.closest("table"), box = table.parentElement, id = `pv-col-${k}-${right ? 1 : 0}`;
    let e = document.getElementById(id);
    if (!e) { e = document.createElement("div"); e.id = id; e.style.position = "absolute"; e.style.pointerEvents = "none"; box.appendChild(e); if (getComputedStyle(box).position === "static") box.style.position = "relative"; }
    const a = h.cells[k].getBoundingClientRect(), t = table.getBoundingClientRect(), p = box.getBoundingClientRect();
    Object.assign(e.style, { left: a.left - p.left + "px", top: t.top - p.top + "px", width: a.width + "px", height: t.height + "px" });
    return e;
  },
  // the heatmap's square of a cluster and a marker, as a page point; and a cluster's whole row, as an element
  square: (cluster, marker) => () => { const [g, i, j] = UI.heat(cluster, marker), f = g._fullLayout, r = g.getBoundingClientRect(); return [r.left + f._size.l + f.xaxis.c2p(i), r.top + f._size.t + f.yaxis.c2p(j)]; },
  heat: (cluster, marker) => {
    const g = [...document.querySelectorAll(".js-plotly-plot")].find((e) => e.offsetParent), d = g._fullData.find((t) => t.type === "heatmap");
    return [g, marker ? d.x.indexOf(marker) : 0, d.y.findIndex((v) => String(v).split(/\D/)[0] === String(cluster))];
  },
  heatRow: (cluster) => () => {
    const [g, , j] = UI.heat(cluster), f = g._fullLayout, id = "pv-heat-" + cluster, h = f._size.h / g._fullData.find((t) => t.type === "heatmap").y.length;
    let e = document.getElementById(id); if (!e) { e = document.createElement("div"); e.id = id; e.style.position = "absolute"; e.style.pointerEvents = "none"; g.parentElement.appendChild(e); if (getComputedStyle(g.parentElement).position === "static") g.parentElement.style.position = "relative"; }
    const top = g.offsetTop + f._size.t + f.yaxis.c2p(j) - h / 2;
    Object.assign(e.style, { left: g.offsetLeft + 60 + "px", top: top - 1 + "px", width: f._size.l + f._size.w - 58 + "px", height: h + 2 + "px" });
    return e;
  },
  // a view in the sidebar, by its name
  view: (name) => vis("button, [role=button], [role=radio]", new RegExp("^" + name + "$")),
  // Related clusters: the slider at a number of groups, a group's card, a cluster's chip and its x
  cut: (groups) => () => {
    const t = document.querySelector(".sm-related-slider").firstElementChild.getBoundingClientRect(), n = document.querySelectorAll(".sm-related-row").length;
    return [t.left + 6 + ((groups - 1) / (n - 1)) * (t.width - 12), t.top + t.height / 2];
  },
  card: (id) => () => document.querySelector(`.sm-related-gcard [data-chip="${id}"]`)?.closest(".sm-related-gcard"),
  chip: (id) => () => document.querySelector(`[data-chip="${id}"]`),
  chipX: (id) => () => document.querySelector(`[data-chip="${id}"] .sm-vfocus-x`),
  // Name groups: a cluster's eye and its Name box
  eye: (g) => `.sm-annot-eye[data-group="${g}"]`,
  nameBox: (g) => () => [...document.querySelectorAll(".sm-cell input")].filter((e) => e.offsetParent && e.getBoundingClientRect().width > 150)
    .find((e) => { const a = e.getBoundingClientRect(), b = document.querySelector(UI.eye(g)).getBoundingClientRect(); return Math.abs(a.top + a.height / 2 - b.top - b.height / 2) < 8; }),
  // a place on the page as an element a ring can go round: a box in the element's own fractions
  part: (id, target, x0, y0, x1, y1) => () => {
    const t = target(); if (!t) return null;
    let e = document.getElementById(id);
    if (!e) { e = document.createElement("div"); e.id = id; e.style.position = "absolute"; e.style.pointerEvents = "none"; t.appendChild(e); if (getComputedStyle(t).position === "static") t.style.position = "relative"; }
    Object.assign(e.style, { left: x0 * 100 + "%", top: y0 * 100 + "%", width: (x1 - x0) * 100 + "%", height: (y1 - y0) * 100 + "%" });
    return e;
  },
  // the starting rows of a viewer take: name, colour, raw window, on/off
  async channels(h, list, selected = 0) {
    await h.sb.applyLaunchChannels(list.map(([name, color, range, on = true]) =>
      ({ name, color: color || undefined, range: range || undefined, enabled: on })), { silent: true });
    h.sb.selectSlot(selected, { enable: false });
  },
};

// the HUD: "Cell types by clustering · <chapter> · k of 7"; bottom left in the notebook, top right in the viewer (at: "top")
const CH = ["", "Correct the samples", "Cluster the cells", "Look at the markers", "Group the clusters", "The knowledge base", "Name the groups", "Clustering or gating"];
function hud(k, duration, { from = 0.4, at = "bottom-left", then = [] } = {}) {
  const keys = [[from, k], ...then];
  return { label: "Cell types by clustering", from: from - 0.5, to: duration + 5, total: 7, at: at === "top" ? undefined : at,
           chapters: keys.map(([t, c]) => [t, CH[c]]), progress: (s) => { let v = k; for (const [t, c] of keys) if (s >= t) v = c; return v; } };
}

const ease = (e) => (e < 0.5 ? 4 * e * e * e : 1 - Math.pow(-2 * e + 2, 3) / 2);
// scroll an element as a pure function of time: keys [[t, y]], eased between them; y may be a function returning a
// scrollTop (read once, at its key); null leaves the page where the app put it
function scrollEl(sel, keys, dur = 0.9) {
  const memo = new Map();
  const at = (i) => { const y = keys[i][1]; if (typeof y !== "function") return y; if (!memo.has(i)) memo.set(i, y()); return memo.get(i); };
  return (s) => {
    const el = document.querySelector(sel);
    if (!el || s < keys[0][0]) return;
    let y = at(0);
    for (let i = 1; i < keys.length; i++) {
      if (s < keys[i][0]) break;
      const from = y, to = at(i);
      y = from + (to - from) * ease(Math.min(1, (s - keys[i][0]) / dur));
    }
    if (Math.abs(el.scrollTop - y) > 0.4) el.scrollTop = y;
  };
}
// the notebook's scrollTop that puts an element `top` px below the top of the window
const scrollTo = (target, top = 130) => () => {
  const m = document.querySelector(UI.main), e = typeof target === "function" ? target() : document.querySelector(target);
  return e && m ? Math.max(0, Math.min(m.scrollHeight - m.clientHeight, m.scrollTop + e.getBoundingClientRect().top - top)) : (m ? m.scrollTop : 0);
};

// a point beside an element's middle
const beside = (target, dx, dy = 0) => () => { const r = target().getBoundingClientRect(); return [r.left + r.width / 2 + dx, r.top + r.height / 2 + dy]; };

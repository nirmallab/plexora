// Shared by every app take of "View data" (stage_take.sh puts it in front of each take's storyboard): the targets in the
// sheet, the HUD, and small helpers. A target is a selector, or a function returning an element or a page point.

// the first VISIBLE element matching a selector, optionally holding some text
const vis = (sel, text) => () => [...document.querySelectorAll(sel)]
  .find((e) => e.offsetParent !== null && e.getBoundingClientRect().width > 0
    && (!text || (text instanceof RegExp ? text.test(e.textContent.trim()) : e.textContent.trim().includes(text))));
const last = (sel, text) => () => [...document.querySelectorAll(sel)].filter((e) => e.offsetParent && (!text || text.test(e.textContent.trim()))).pop();
// boxes over the page (elements a ring can go round), beside an element and scrolled with it
const over = (host, id, l, t, w, h) => {
  let e = document.getElementById(id); if (!e) { e = document.createElement("div"); e.id = id; e.style.position = "absolute"; e.style.pointerEvents = "none"; host.appendChild(e); if (getComputedStyle(host).position === "static") host.style.position = "relative"; }
  Object.assign(e.style, { left: l + "px", top: t + "px", width: w + "px", height: h + "px" }); return e;
};
const UI = {
  open: vis('.sm-tbtn[data-guide="tool:dataview"]'), close: vis('button[aria-label="Close View data"]'),
  sheet: ".sm-dv", title: vis(".sm-dv header, .sm-sheet-head"),
  tab: (name) => vis(".sm-sheet-head .sm-ui-seg-opt", new RegExp("^" + name + "$")),
  chip: (label) => vis(".sm-dvd-chip", new RegExp("^" + label)),                         // Show, Layer, Split by, Measure
  btn: (name) => vis(".sm-dvd-bar button", new RegExp("^" + name + "$")),                // By median, Compare groups, + Combination, a kind of plot
  icon: (label) => vis(`.sm-dvd-bar button[aria-label="${label}"]`),
  opt: (re) => vis(".sm-ui-opt-name", re), pick: (re) => () => vis(".sm-ui-opt-name", re)()?.closest(".sm-ui-opt"),
  popx: vis(".sm-ui-picker .sm-ui-pop-x, .sm-ui-pop-x"),
  panel: (name) => () => [...document.querySelectorAll("section.sm-dvd-panel")].find((s) => s.offsetParent && s.querySelector("h3")?.textContent.trim() === name),
  plot: (name) => () => UI.panel(name)()?.querySelector(".js-plotly-plot"),
  // one group of a plot (its place on the x axis), as tall as the plot or from one value to another; `w`: half its width in groups
  group: (name, group, { w = 0.5, from, to } = {}) => () => {
    const g = UI.plot(name)(); if (!g?._fullLayout) return null; const f = g._fullLayout, a = f.xaxis, y = f.yaxis, s = f._size;
    const names = a.type === "category" ? a._categories : null; let i = names ? names.indexOf(group) : -1;
    if (i < 0) { const k = (a.ticktext || []).indexOf(group); i = k < 0 ? (typeof group === "number" ? group : -1) : a.tickvals[k]; }
    if (i < 0) return null;
    const c = (v) => a._offset + (names ? a.c2p(v) : a.c2p(v)), top = to === undefined ? s.t : y._offset + y.c2p(to), low = from === undefined ? s.t + s.h : y._offset + y.c2p(from);
    return over(g, "pv-gr-" + (name + group).replace(/\W/g, ""), c(i - w), top, c(i + w) - c(i - w), low - top);
  },
  // a part of a plot, as fractions of its area
  zone: (name, id, x0, y0, x1, y1) => () => { const g = UI.plot(name)(), s = g?._fullLayout?._size; return s && over(g, "pv-zn-" + id, s.l + s.w * x0, s.t + s.h * y0, s.w * (x1 - x0), s.h * (y1 - y0)); },
  // Spatial
  map: () => [...document.querySelectorAll(".sm-dvs canvas")].find((e) => e.offsetParent && e.width > 300),
  spot: (fx, fy) => () => { const r = UI.map().getBoundingClientRect(); return [r.left + r.width * fx, r.top + r.height * fy]; },
  side: (name) => vis(".sm-dvs .sm-scol-head", new RegExp("^" + name)),
  legend: (name) => vis(".sm-dvs .sm-emb-legend-row", new RegExp("^" + name)),
  color: vis(".sm-dvs .sm-emb-pick.is-color"),
  mode: (name) => vis(".sm-dvs button, .sm-dvs [role=radio]", new RegExp("^" + name + "$")),
};
const press = (e) => { if (!e) return false; ["pointerdown", "mousedown", "pointerup", "mouseup", "click"].forEach((k) => e.dispatchEvent(new (k[0] === "p" ? PointerEvent : MouseEvent)(k, { bubbles: true, cancelable: true }))); return true; };
const pressed = (t) => () => press(typeof t === "function" ? t() : document.querySelector(t));
// work done unfilmed at the start of a take: each step is tried until it answers true, then the next; for a `wait` cue
const drive = (...steps) => { let i = 0, rest = 0; return () => { if (rest-- > 0) return false; if (i < steps.length) { if (steps[i]()) { i++; rest = 12; } return false; } return true; }; };

// View data as an earlier take left it, off film: its tabs keep their settings in the browser, per notebook, and each take
// starts in a new one. tab: overview, map, spatial, dist, abund; set: {dist: {...}, abund: {...}, spatial: {...}}
const NB = () => location.pathname.split("/").pop();
const asLeft = (tab, set = {}) => () => {
  localStorage.setItem("plexora:scimap-dv:" + NB(), JSON.stringify({ tab }));
  Object.entries(set).forEach(([k, v]) => localStorage.setItem(`plexora:scimap-dv-${k}:` + NB(), JSON.stringify(v))); return true;
};
const opened = (tab, set, ready) => drive(asLeft(tab, set), () => !!UI.open(), pressed(UI.open), ready, () => true, () => true);
const drawn = (name) => () => !!UI.plot(name)()?.querySelector(".main-svg");
const imageUp = () => [...document.querySelectorAll(".sm-dvs canvas")].filter((e) => e.offsetParent && e.width > 300).length >= 2;
// the settings the takes hand on
const MARKERS = ["m:CD8a", "m:PD-1", "m:Ki67"], BOTH = { id: "c1", name: "", logic: "and", terms: [{ marker: "CD8a", pos: true }, { marker: "PD-1", pos: true }], ref: null };

// the HUD: "View data · <chapter> · k of 5"
const CH = ["", "Overview", "Abundance", "Distributions", "Spatial", "Data"];
function hud(k, duration, { from = 0.4 } = {}) {
  return { label: "View data", from: from - 0.5, to: duration + 5, total: 5, chapters: [[from, CH[k]]], progress: () => k };
}

const ease = (e) => (e < 0.5 ? 4 * e * e * e : 1 - Math.pow(-2 * e + 2, 3) / 2);
// scroll an element as a pure function of time: keys [[t, y]], eased between them
function scrollEl(sel, keys, dur = 0.9) {
  return (s) => {
    const el = document.querySelector(sel);
    if (!el || s < keys[0][0]) return;
    let y = keys[0][1];
    for (let i = 1; i < keys.length && s >= keys[i][0]; i++) y = keys[i - 1][1] + (keys[i][1] - keys[i - 1][1]) * ease(Math.min(1, (s - keys[i][0]) / dur));
    if (Math.abs(el.scrollTop - y) > 0.4) el.scrollTop = y;
  };
}
const START = [0.02, { do: "wait", until: () => !!UI.open(), label: "the notebook", max: 200 }];
const AWAY = [1700, 1000];                                                                  // where the cursor rests: no hover card there
// a press at T: the cursor sets off before it; `until`: what the page must show before the take goes on
const at = (T, sel, move = 0.7, until = null, label = "") => [...PV.tap(T - move - 0.3, sel, { move }), ...(until ? [[T + 0.1, { do: "wait", until, label, max: 400 }]] : [])];
const ring = (t, sel, dur = 1.8) => [t, { do: "ring", sel, dur, focus: false }];
const move = (t, to, dur = 0.7) => [t, { do: "move", to, dur }];
const from = (ready, x = 900, y = 760) => [START, [0.03, { do: "wait", until: ready, label: "View data", max: 400 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [x, y], dur: 0.05 }]];

// the Overview: its numbers, its cards, the bars of Cells per image, a label column's row and the step that made it
UI.fact = (i) => () => { const s = vis(".sm-dvo-facts")(); return s && [...s.querySelectorAll("*")].filter((e) => /^(cells|images|markers|metadata columns)$/.test(e.textContent.trim()) && !e.children.length)[i]?.parentElement; };
UI.card = (name) => () => [...document.querySelectorAll(".sm-dvo-card")].find((e) => e.offsetParent && e.querySelector("h3")?.textContent.trim() === name);
UI.label = (name) => () => [...document.querySelectorAll(".sm-dvo-annot-row")].find((e) => e.offsetParent && new RegExp("^" + name + "\\d").test(e.textContent.trim()));
UI.maker = (name) => () => [...UI.label(name)().children].pop();
// the top of one group's bar
UI.onBar = (name, group) => () => { const b = UI.group(name, group)(), r = b.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height * 0.45]; };
// the tissue on the map: a page point, and a box, as fractions of the square its cells cover
UI.square = () => { const r = UI.map().getBoundingClientRect(), s = UI.mode("Image overlay")()?.getAttribute("aria-checked") === "true" ? [0.242, 0.758, 0, 1] : [0.262, 0.7385, 0.039, 0.9565]; return [r.left + r.width * s[0], r.top + r.height * s[2], r.width * (s[1] - s[0]), r.height * (s[3] - s[2])]; };
UI.tissue = (fx, fy) => () => { const [x, y, w, h] = UI.square(); return [x + w * fx, y + h * fy]; };
UI.spotbox = (id, x0, y0, x1, y1) => () => { const [x, y, w, h] = UI.square(), p = UI.map().parentElement, o = p.getBoundingClientRect(); return over(p, "pv-sb-" + id, x + w * x0 - o.left, y + h * y0 - o.top, w * (x1 - x0), h * (y1 - y0)); };

// Shared by every app take of "Subsets" (stage_take.sh puts it in front of each take's storyboard): the targets in the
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
const exact = (n) => new RegExp("^" + n.replace(/[+]/g, "\\$&") + "$");
const UI = {
  open: vis('.sm-tbtn[data-guide="tool:subset"]'), done: vis(".sb-done"), undo: vis('.sb-head-btn[aria-label="Undo"]'),
  // the tree
  node: (name) => () => [...document.querySelectorAll(".sb-sheet .sb-node")].find((e) => e.offsetParent && e.querySelector(".sb-name")?.textContent.trim() === name),
  inNode: (name, sel) => () => UI.node(name)()?.querySelector(sel),
  plus: (name) => UI.inNode(name, ".sb-add"), dots: (name) => UI.inNode(name, ".sb-more"),
  badge: (name) => () => [...(UI.node(name)()?.querySelectorAll("*") || [])].find((e) => !e.children.length && /^In use$/i.test(e.textContent.trim())),
  menu: (re) => vis(".sb-menu-item", re),
  // the card on the left
  name: vis("input.sb-card-name"), card: (sel) => vis(".sb-card " + sel),
  count: vis(".sb-card-counts, .sb-card .sb-counts"),
  // the panel
  panel: ".sbb", kind: (name) => vis(".sbb .sbb-kind", new RegExp("^" + name)), row: (re) => vis(".sbb .sbb-row", re), value: (re) => vis(".sbb .sbb-valrow", re),
  btn: (re) => vis(".sbb button", re), seg: (name) => vis(".sbb button, .sbb [role=radio]", exact(name)), part: (i) => () => document.querySelectorAll(".sbb .sbb-part")[i],
  text: (re) => vis(".sbb .sb-sumtext", re), finish: vis(".sbb-foot .is-primary"), foot: vis(".sbb-foot"), x: vis(".sbb-x"),
  // the small map
  map: vis(".sb-map-body"), mapBtn: (label) => vis(`.sb-map-btn[aria-label="${label}"]`), mode: (name) => vis(".sb-map-mode button, .sb-map-mode [role=radio]", exact(name)), image: vis(".sb-map-image"),
  mapFoot: vis(".sb-map-foot, .sb-map-count"), opt: (re) => () => vis(".sm-ui-opt", re)(),
  // the notebook
  data: vis(".sm-tbtn.is-data"),
  cell: (tool, i = -1) => () => [...document.querySelectorAll(".sm-cell[data-cell]")].filter((e) => e.offsetParent && e.querySelector(".sm-cell-head")?.textContent.includes(tool)).at(i),
  pill: (tool, i) => () => UI.cell(tool, i)()?.querySelector(".sm-data-chip"), head: (tool, i) => () => UI.cell(tool, i)()?.querySelector(".sm-cell-head"),
  inCell: (tool, i, re) => () => [...(UI.cell(tool, i)()?.querySelectorAll("button") || [])].find((e) => e.offsetParent && re.test(e.textContent.trim())),
  main: () => document.querySelector(".sm-main"),
};
// some words in a step's text, as a box to ring; and the plot, or a band of it (fractions of its area from the top)
const words = (tool, i, re) => () => {
  const c = UI.cell(tool, i)(); if (!c) return null; const w = document.createTreeWalker(c, NodeFilter.SHOW_TEXT); let n;
  while ((n = w.nextNode())) { const m = n.data.match(re); if (m && n.parentElement.offsetParent) { const r = document.createRange(); r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length); const q = r.getBoundingClientRect(), o = c.getBoundingClientRect(); return over(c, "pv-w-" + i, q.left - o.left - 4, q.top - o.top - 3, q.width + 8, q.height + 6); } }
  return null;
};
const band = (tool, i, y0, y1, id) => () => { const g = [...(UI.cell(tool, i)()?.querySelectorAll(".js-plotly-plot") || [])].find((e) => e.offsetParent), z = g?._fullLayout?._size; return z && over(g, "pv-b-" + id, z.l, z.t + z.h * y0, z.w, z.h * (y1 - y0)); };
// the notebook scrolled so that a step's head is at a height of the page: keys [t, step, y], or [t, null, scrollTop]
const scrolls = (keys, dur = 0.9) => { const at0 = {}; return (s) => {
  const k = keys.filter((q) => s >= q[0]).pop(), m = UI.main(); if (!k || !m) return; const id = keys.indexOf(k); at0[id] ??= m.scrollTop;
  const e = Math.min(1, (s - k[0]) / dur); if (s > k[0] + dur + 1.2) return;
  const c = k[1] && k[1](), to = k[1] ? (c ? m.scrollTop + c.getBoundingClientRect().top - k[2] : m.scrollTop) : k[2]; m.scrollTop = at0[id] + (Math.min(to, m.scrollHeight - m.clientHeight) - at0[id]) * ease(e); }; };
// a point of the map (or of the image on it), as fractions of its box
const onMap = (fx, fy) => () => { const r = UI.map().getBoundingClientRect(); return [r.left + r.width * fx, r.top + r.height * fy]; };
const say = (el, re) => () => re.test(el()?.textContent || "");
const press = (e) => { if (!e) return false; ["pointerdown", "mousedown", "pointerup", "mouseup", "click"].forEach((k) => e.dispatchEvent(new (k[0] === "p" ? PointerEvent : MouseEvent)(k, { bubbles: true, cancelable: true }))); return true; };
const pressed = (t) => () => press(typeof t === "function" ? t() : document.querySelector(t));
// work done unfilmed at the start of a take: each step is tried until it answers true, then the next; for a `wait` cue
const drive = (...steps) => { let i = 0, rest = 0; return () => { if (rest-- > 0) return false; if (i < steps.length) { if (steps[i]()) { i++; rest = 12; } return false; } return true; }; };

// Subsets as the take before left it, off film: the group selected and the map's image are kept in the browser, and each take
// starts in a new one. node: its name; map: {image, mode, wide}
const NB = () => location.pathname.split("/").pop();
const opened = (node, map = {}, ready = () => true) => drive(
  () => { localStorage.setItem("scimap.subsetMap.v1", JSON.stringify({ image: "CRC_01", mode: "map", ...map })); return !!UI.open(); },
  pressed(UI.open), () => !!UI.node(node)(), pressed(UI.node(node)), () => !document.querySelector(".sb-confirm-scrim") || (press(vis("button", /^Only look$/)()), false), () => true, () => !UI.x() || (press(UI.x()), false), () => !/…/.test(UI.node(node)().textContent), ready, () => true, () => true);

// the HUD: "Subsets · <chapter> · k of 8"
const CH = ["", "The tree", "T cells", "One level down", "On the tissue", "More conditions", "Tidy up", "Use a group", "Change a group"];
function hud(k, duration, { from = 0.4 } = {}) {
  return { label: "Subsets", from: from - 0.5, to: duration + 5, total: 8, chapters: [[from, CH[k]]], progress: () => k };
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
const AWAY = [1120, 1010];                                                                  // where the cursor rests: the empty canvas under the tree
// a press at T: the cursor sets off before it, the ring goes with the press (what it opens often covers the button); `until`: what the page must show before the take goes on
const at = (T, sel, move = 0.7, until = null, label = "") => [...PV.tap(T - move - 0.3, sel, { move, ring: false }), ...(Array.isArray(sel) ? [] : [[T - 0.55 * move - 0.3, { do: "ring", sel, dur: 0.55 * move + 0.42 }]]), ...(until ? [[T + 0.1, { do: "wait", until, label, max: 400 }]] : [])];
const ring = (t, sel, dur = 1.8) => [t, { do: "ring", sel, dur, focus: false }];
const move = (t, to, dur = 0.7) => [t, { do: "move", to, dur }];
const from = (ready, x = 900, y = 760) => [START, [0.03, { do: "wait", until: ready, label: "Subsets", max: 400 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [x, y], dur: 0.05 }]];


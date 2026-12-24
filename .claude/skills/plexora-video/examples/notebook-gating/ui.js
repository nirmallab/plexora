// Shared by every app take of "Cell types by gating" (stage_take.sh puts it in front of each take's storyboard):
// the targets in the notebook (the Gate step, the cell type builder, its result) and in the viewer's Thresholding
// card, the HUD, and small helpers. A target is a selector, or a function returning an element or a page point.

// the first VISIBLE element matching a selector, optionally holding some text
const vis = (sel, text) => () => [...document.querySelectorAll(sel)]
  .find((e) => e.offsetParent !== null && e.getBoundingClientRect().width > 0
    && (!text || (text instanceof RegExp ? text.test(e.textContent.trim()) : e.textContent.trim().includes(text))));
const step = (title) => () => [...document.querySelectorAll(".sm-cell[data-cell]")].filter((c) => c.querySelector(".sm-cell-title")?.textContent.trim() === title).pop();
const within = (title, sel, text) => () => { const c = step(title)(); return c && [...c.querySelectorAll(sel)].find((e) => e.offsetParent && (!text || (text instanceof RegExp ? text.test(e.textContent.trim()) : e.textContent.trim().includes(text)))); };
const GATE = "Gate on the data", TYPES = "Cell types from gates";
const EV = () => (typeof CSVGatingList !== "undefined" ? CSVGatingList : window.CSVGatingList).events;

const UI = {
  // ---- the notebook
  tool: (id) => `[data-guide="tool:${id}"]`,
  main: ".sm-main",
  gateOnImage: within(GATE, "button", /Gate on the image/),
  autoGate: ".sm-gate-autobtn",
  mark: (m) => () => [...document.querySelectorAll(".sm-gate-mk")].find((b) => b.offsetParent && b.textContent.trim() === m),
  gateTab: (t) => () => [...document.querySelectorAll(".sm-gate-tabs button")].find((b) => b.textContent.trim() === t),
  // an image's gate on its own histogram, and the place on it where a gate of `v` would stand
  bar: (image) => () => document.querySelector(`.sm-gate-bar[aria-label*="${image}"]`),
  barAt: (image, v) => () => {
    const e = UI.bar(image)(), r = e.closest(".sm-gate-hist").getBoundingClientRect(), b = e.getBoundingClientRect(), lo = +e.getAttribute("aria-valuemin"), hi = +e.getAttribute("aria-valuemax");
    return [r.left + (v - lo) / (hi - lo) * r.width, b.top + b.height / 2];
  },
  imageRow: (image) => () => { let e = UI.bar(image)(); while (e && !/\bsm-gate-r\b/.test(e.className)) e = e.parentElement; return e; },
  applyGates: within(GATE, "button", /^Apply gates$/),
  run: vis("button", /^Run phenotyping$/),
  // ---- the viewer
  imageCard: () => document.querySelector('[data-layer-card="__image__"]'),
  imageHeader: () => UI.imageCard()?.querySelector(".layer-card-header"),
  gateCard: () => document.querySelector('section.tool-card[data-tool-card="gating"]'),
  gateHeader: () => UI.gateCard()?.querySelector(".tool-card-title"),
  rows: () => [...document.querySelectorAll('[data-layer-card="__image__"] .channel-slot[data-slot]')],
  row: (name) => UI.rows().find((r) => r.querySelector(".marker-combobox-input")?.value === name),
  markerInput: "#gate_marker_select input",
  option: (value) => () => [...document.querySelectorAll(`.marker-combobox-option[data-value="${value}"]`)].find((e) => e.offsetParent !== null),
  auto: "#gate_auto_button",
  back: vis("#sm_viewer_return button", /^Done/),
  // a page point on the image, from full-resolution image px
  at: (x, y) => () => {
    const v = window.__plexora?.seaDragonViewer?.viewer, item = v?.world?.getItemAt(0);
    if (!item) return null;
    const p = item.imageToViewerElementCoordinates(new OpenSeadragon.Point(x, y)), r = v.element.getBoundingClientRect();
    return [r.left + p.x, r.top + p.y];
  },
  // the starting rows of a take: name, colour, raw window, on/off
  async channels(h, list, selected = 0) {
    await h.sb.applyLaunchChannels(list.map(([name, color, range, on = true]) =>
      ({ name, color: color || undefined, range: range || undefined, enabled: on })), { silent: true });
    h.sb.selectSlot(selected, { enable: false });
  },
  // white cell outlines at full opacity: in a gating shot they are the point
  outlines(h) {
    const b = document.querySelector("#cell_mode_outlines");
    if (b && !b.classList.contains("active") && b.getAttribute("aria-pressed") !== "true") b.click();
    h.iv.setCellDisplayOpacity?.(1);
    const vc = window.__plexora.viewerControls, layer = vc?.activeLayer?.();
    if (layer) {
      h.iv.setLayerOpacity?.(layer.name, 1);
      window.dispatchEvent(new CustomEvent("plexora:cell-layer-opacity-changed", { detail: { layer: layer.name, value: 1 } }));
    }
    vc?.paintLayerOpacity?.();
  },
  gate(h, name, low) {
    h.ctrl.setGateMarker(name, { force: true });
    if (low) h.ctrl.setGateRange([low, h.ctrl.getGateRange(name)[1]], EV().SELECTION_CHANGED);
  },
};
const NUC = ["Hoechst", "#3a5596", [800, 14000]];

// the HUD: "Cell types by gating · <chapter> · k of 6"; bottom left in the notebook, top right in the viewer (at: "top")
const CH = ["", "Add the gates", "Gate on the image", "Finish in the notebook", "The knowledge base", "Cell types", "Check the result"];
function hud(k, duration, { from = 0.4, at = "bottom-left", then = [] } = {}) {
  const keys = [[from, k], ...then];
  return { label: "Cell types by gating", from: from - 0.5, to: duration + 5, total: 6, at: at === "top" ? undefined : at,
           chapters: keys.map(([t, c]) => [t, CH[c]]), progress: (s) => { let v = k; for (const [t, c] of keys) if (s >= t) v = c; return v; } };
}

const ease = (e) => (e < 0.5 ? 4 * e * e * e : 1 - Math.pow(-2 * e + 2, 3) / 2);
// scroll an element: keys [[t, y]], each eased to from where the element stands when its key comes; y may be a function
// returning a scrollTop (read once, at its key); null leaves the page where the app put it
function scrollEl(sel, keys, dur = 0.9) {
  const to = new Map(), start = new Map();
  return (s) => {
    const el = document.querySelector(sel);
    let i = -1;
    while (i + 1 < keys.length && s >= keys[i + 1][0]) i++;
    if (!el || i < 0 || keys[i][1] === null) return;
    if (!to.has(i)) { const y = keys[i][1]; to.set(i, typeof y === "function" ? y() : y); start.set(i, i ? el.scrollTop : to.get(i)); }
    const y = start.get(i) + (to.get(i) - start.get(i)) * ease(Math.min(1, (s - keys[i][0]) / dur));
    if (Math.abs(el.scrollTop - y) > 0.4) el.scrollTop = y;
  };
}
// the notebook's scrollTop that puts an element `top` px below the top of the window
const scrollTo = (target, top = 130) => () => {
  const m = document.querySelector(UI.main), e = typeof target === "function" ? target() : document.querySelector(target);
  return e && m ? Math.max(0, Math.min(m.scrollHeight - m.clientHeight, m.scrollTop + e.getBoundingClientRect().top - top)) : (m ? m.scrollTop : 0);
};

// A drag of the viewer's gate slider. Chrome drops a native range drag when the recorder takes its screenshot, so
// while the press is held the handle follows the cursor through the slider's own path: its <input type=range> gets
// the value under the cursor and an "input" event each frame, a "change" on release -- what a drag sends.
const SL = { root: () => document.querySelector("#gate_slider"), low: () => SL.root().querySelector(".plx-slider-input.is-low"),
  point: (value) => () => {
    const i = SL.low(), t = SL.root().querySelector(".plx-slider-track").getBoundingClientRect();
    const f = ((value ?? +i.value) - +i.min) / (+i.max - +i.min);
    return [t.left + 7 + f * (t.width - 14), t.top + t.height / 2];
  } };
function slide(t, to, { move = 0.8, carry = 1.6 } = {}) {
  const t0 = t + move + 0.15; (slide.spans = slide.spans || []).push([t0, t0 + 0.12 + carry]);
  return [[t, { do: "move", to: SL.point(), dur: move }], [t0, { do: "press" }], [t0 + 0.1, { do: "move", to: SL.point(to), dur: carry }]];
}
slide.track = (s) => {
  const span = (slide.spans || []).find(([a, b]) => s >= a && s <= b);
  if (!span) { if (slide.held) { slide.held.dispatchEvent(new Event("change", { bubbles: true })); slide.held = null; } return; }
  const i = SL.low(), r = SL.root().querySelector(".plx-slider-track").getBoundingClientRect();
  const f = Math.max(0, Math.min(1, (PV.state.cur[0] - r.left - 7) / (r.width - 14)));
  i.value = String(+i.min + f * (+i.max - +i.min)); i.dispatchEvent(new Event("input", { bubbles: true })); slide.held = i;
};
// a cell type's box in the builder's tree, by the start of its name; big: in the large view, over the step's own
UI.node = (name, big) => () => { const l = [...document.querySelectorAll(".node.sg, #ctb-world .node")].filter((e) => e.offsetParent && e.textContent.trim().startsWith(name)); return big ? l.pop() : l[0]; };
// a place on the result's heatmap (a marker's column in a type's row), as an element a ring can go round
UI.heat = (types, markers) => () => {
  const gd = step(TYPES)()?.querySelector(".js-plotly-plot"), l = gd?._fullLayout;
  if (!l) return null;
  const id = "pv-heat-" + [...types, ...markers].join("_").replace(/\W/g, "");
  let e = document.getElementById(id);
  if (!e) { e = document.createElement("div"); e.id = id; gd.appendChild(e); if (getComputedStyle(gd).position === "static") gd.style.position = "relative"; }
  const x = l.xaxis, y = l.yaxis, w = x._length / gd.data[0].x.length, h = y._length / gd.data[0].y.length;
  const xs = markers.map((m) => x._offset + x.d2p(m)), ys = types.map((t) => y._offset + y.d2p(t));
  Object.assign(e.style, { position: "absolute", left: Math.min(...xs) - w / 2 + "px", top: Math.min(...ys) - h / 2 + "px",
    width: Math.max(...xs) - Math.min(...xs) + w + "px", height: Math.max(...ys) - Math.min(...ys) + h + "px" });
  return e;
};
// a point beside an element's middle
const beside = (target, dx, dy = 0) => () => { const r = target().getBoundingClientRect(); return [r.left + r.width / 2 + dx, r.top + r.height / 2 + dy]; };

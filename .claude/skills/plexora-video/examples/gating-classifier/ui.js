// Shared by every app take of the gating + classifier video (stage_take.sh puts it
// in front of each take's storyboard). Cursor targets in the real Thresholding card,
// found by the ids the gating plugin builds (README lists them); a function that
// returns a page point [x, y] is a target too (pv.js centreOf).
const EV = () => (typeof CSVGatingList !== "undefined" ? CSVGatingList : window.CSVGatingList).events;
const UI = {
  imageCard: () => document.querySelector('[data-layer-card="__image__"]'),
  rows: () => [...document.querySelectorAll('[data-layer-card="__image__"] .channel-slot[data-slot]')],
  row: (name) => UI.rows().find((r) => r.querySelector(".marker-combobox-input")?.value === name),
  inRow: (name, sel) => () => UI.row(name)?.querySelector(sel),
  markerInput: "#gate_marker_select input",
  option: (value) => () => [...document.querySelectorAll(`.marker-combobox-option[data-value="${value}"]`)]
    .find((e) => e.offsetParent !== null),
  // the open menu's item (a closed menu can stay in the page, hidden: take the visible one)
  menuItem: (label) => () => [...document.querySelectorAll('.plx-menu [role^="menuitem"], .plx-menu button')]
    .filter((e) => e.offsetParent !== null && e.getBoundingClientRect().width > 0)
    .reverse().find((e) => (e.getAttribute("aria-label") || e.innerText || "").trim().startsWith(label)),
  // a page point on the image, from full-resolution image px (the cells' centroids)
  cell: (x, y) => () => {
    const v = window.__plexora?.seaDragonViewer?.viewer;
    const item = v?.world?.getItemAt(0);
    if (!item) return null;
    const p = item.imageToViewerElementCoordinates(new OpenSeadragon.Point(x, y));
    const r = v.element.getBoundingClientRect();
    return [r.left + p.x, r.top + p.y];
  },
  // a handle of a PlexoraSlider at its current value (value == null), or at `value`:
  // the gate slider is linear in the marker's own units; the contrast slider over the
  // image is log-scaled raw intensity, its range on its number boxes (like Image Channels)
  handle: (bar, which, value) => () => {
    const root = typeof bar === "string" ? document.querySelector(bar) : bar;
    const t = root?.querySelector(".plx-slider-track")?.getBoundingClientRect();
    if (!t) return null;
    const f = value == null
      ? +getComputedStyle(root.querySelector(".plx-slider")).getPropertyValue(which === "lo" ? "--plx-lo" : "--plx-hi")
      : Math.max(0, Math.min(1, SLIDERS[bar].frac(root, value)));
    const thumb = 14;                                   // native range thumb: centre travels inside the track
    return [t.left + thumb / 2 + f * (t.width - thumb), t.top + t.height / 2];
  },
  // the starting rows of a take: name, colour, raw window, on/off; then which row is selected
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
    // with a tool open, its layer is the one drawn (gating opens it at 70 %): set it
    // and tell the tool, which keeps the value for the project
    const vc = window.__plexora.viewerControls;
    const layer = vc?.activeLayer?.();
    if (layer) {
      h.iv.setLayerOpacity?.(layer.name, 1);
      window.dispatchEvent(new CustomEvent("plexora:cell-layer-opacity-changed", { detail: { layer: layer.name, value: 1 } }));
    }
    vc?.paintLayerOpacity?.();
  },
  // the Thresholding card (a tool card, not a layer card) and the title button that folds it
  gateCard: () => document.querySelector('section.tool-card[data-tool-card="gating"]'),
  gateHeader: () => UI.gateCard()?.querySelector(".tool-card-title"),
  imageHeader: () => UI.imageCard()?.querySelector(".layer-card-header"),
  // the Image card folded (as Thresholding leaves it) or open; the cards fold each
  // other, so a folded Image card also means an open Thresholding card
  imageCardOpen(open) {
    const c = UI.imageCard();
    if (c && c.classList.contains("is-collapsed") === open) UI.imageHeader()?.click();
    const g = UI.gateCard();
    if (!open && g && g.classList.contains("is-collapsed")) UI.gateHeader()?.click();
  },
  // a channel row's raw window, as its contrast bar sets it
  window(h, name, range) {
    const r = UI.row(name);
    if (r) h.sb.setSlotWindow(+r.dataset.slot, range, { commit: true });
  },
  // the gated marker, and its gate, as a take starts (saved like a release on the slider)
  async gate(h, name, range) {
    h.ctrl.setGateMarker(name, { force: true });
    if (range) h.ctrl.setGateRange(range, EV().SELECTION_CHANGED);
  },
};

// value <-> slider fraction, and the value an <input type=range> carries, per slider
const SLIDERS = {
  "#gate_slider": {
    frac: (root, v) => { const i = root.querySelector(".plx-slider-input.is-low"); return (v - +i.min) / (+i.max - +i.min); },
    input: (i, f) => String(+i.min + f * (+i.max - +i.min)),
  },
  "#gate_contrast_control": {
    frac: (root, v) => {
      const n = root.querySelector('input.plx-number');
      const lo = Math.log(+n.min || 1), hi = Math.log(+n.max || 65535);
      return (Math.log(v) - lo) / (hi - lo);
    },
    input: (i, f) => String(Math.round(f * Number(i.max || 1000))),
  },
};

// a real drag: to the start, press, carry to the end, let go
function drag(t, from, to, { move = 0.8, carry = 1.1 } = {}) {
  return [[t, { do: "move", to: from, dur: move }],
          [t + move + 0.15, { do: "down" }],
          [t + move + 0.25, { do: "move", to, dur: carry }],
          [t + move + 0.3 + carry, { do: "up" }]];
}

// A drag of a slider handle. Chrome drops a native range drag when the recorder
// takes its screenshot, so the handle would not move: instead, while the press is
// held, the handle follows the cursor through the slider's own path -- its
// <input type=range> gets the value under the cursor and an "input" event each
// frame, a "change" on release -- which is what a drag sends.
// Returns the cues; slide.track(s) goes in the story's tracks().
function slide(t, bar, which, toValue, { move = 0.7, carry = 1.1 } = {}) {
  const t0 = t + move + 0.15, t1 = t0 + 0.1 + carry;
  (slide.spans = slide.spans || []).push([t0, t1 + 0.02, bar, which]);
  return [[t, { do: "move", to: UI.handle(bar, which), dur: move }],
          [t0, { do: "press" }],
          [t0 + 0.1, { do: "move", to: UI.handle(bar, which, toValue), dur: carry }]];
}
slide.track = (s) => {
  const span = (slide.spans || []).find(([a, b]) => s >= a && s <= b);
  if (!span) {
    if (slide.held) { slide.held.dispatchEvent(new Event("change", { bubbles: true })); slide.held = null; }
    return;
  }
  const root = document.querySelector(span[2]);
  if (!root) return;
  const input = root.querySelector(span[3] === "lo" ? ".plx-slider-input.is-low" : ".plx-slider-input.is-high");
  const r = root.querySelector(".plx-slider-track").getBoundingClientRect();
  const thumb = 14, x = PV.state.cur[0];
  const f = Math.max(0, Math.min(1, (x - r.left - thumb / 2) / (r.width - thumb)));
  input.value = SLIDERS[span[2]].input(input, f);
  input.dispatchEvent(new Event("input", { bubbles: true }));
  slide.held = input;
};

// the corner chapter label: "<part> · <chapter> · k of N"
function hud(label, total, chapters, duration) {
  return { label, from: chapters[0][0] - 0.5, to: duration + 5, total,
           chapters: chapters.map(([t, , name]) => [t, name]),
           progress: (s) => { let k = 0; for (const [t, n] of chapters) if (s >= t) k = n; return k; } };
}
const P1 = "Thresholding", P2 = "Single cell classifier";

// The gates the takes settle on (log1p units, as the Thresholding card shows them;
// near the bundle's reviewed gates for C34, gates.csv), and each take starts from them
const GATES = { "Pan-CK": 6.05, "CD4": 5.80, "PD-L1": 6.40, "CD163": 5.78 };
const full = (h, m) => h.ctrl.getGateRange(m)[1];

// The look, in raw 16-bit units (C34's own percentiles; README)
const HOECHST = ["Hoechst", "#3a5596", [2000, 14000]];

// Shared by every app take of the Segment & Quantify video (stage_take.sh puts it in front
// of each take's storyboard). Cursor targets in the real viewer and the tool's step pages,
// by the ids and classes segquantPages.js builds (README lists them); a function that
// returns an element or a page point [x, y] is a target too (pv.js centreOf).

// the first VISIBLE element matching a selector, optionally holding some text
const vis = (sel, text) => () => [...document.querySelectorAll(sel)]
  .find((e) => e.offsetParent !== null && e.getBoundingClientRect().width > 0
    && (!text || (text instanceof RegExp ? text.test(e.textContent.trim()) : e.textContent.trim().includes(text))));

const UI = {
  // ---- viewer
  toolsMenu: "#navbarToolsDropdown",
  toolsSq: 'a.dropdown-item[data-tool="segquant"]',
  addMask: vis("button", "Add Seg Mask"),
  cellModes: "#cell_display_control",
  mode: (m) => `#cell_mode_${m}`,                       // none | centroids | outlines | filled
  // a page point on the image, from full-resolution image px
  at: (x, y) => () => {
    const v = window.__plexora?.seaDragonViewer?.viewer;
    const item = v?.world?.getItemAt(0);
    if (!item) return null;
    const p = item.imageToViewerElementCoordinates(new OpenSeadragon.Point(x, y));
    const r = v.element.getBoundingClientRect();
    return [r.left + p.x, r.top + p.y];
  },
  // the starting rows of a take: name, colour, raw window, on/off; then which row is selected
  async channels(h, list, selected = 0) {
    await h.sb.applyLaunchChannels(list.map(([name, color, range, on = true]) =>
      ({ name, color: color || undefined, range: range || undefined, enabled: on })), { silent: true });
    h.sb.selectSlot(selected, { enable: false });
  },
  // the tool's controller (state, go(step), render())
  sq: () => window.__plexora?.plugins?.get?.("segquant")?.sidebarController,

  // ---- the sidebar card
  card: '[data-guide="segquant.panel"]',
  steps: "#sq_steps",
  step: (s) => `#sq_steps .sq-step[data-step="${s}"]`,
  measureLink: '#sq_panel .sq-quiet-link[data-step="measure"]',

  // ---- the step page beside the image
  page: ".sq-page",
  head: ".sq-page-head",
  quantifyLink: vis(".sq-text-link", "Quantify from a mask"),
  modelField: ".sq-model-field",
  ddItem: (text) => vis(".plx-dd-item", text),             // an open dropdown's row
  manageModels: ".sq-square-button",
  inputs: ".sq-inputs",
  addChannel: "button.sq-add.plx-dd",
  chan: (name) => () => [...document.querySelectorAll(".sq-chan-card")]
    .find((e) => e.querySelector(".sq-chan-name")?.textContent.trim() === name),
  chanX: (name) => () => UI.chan(name)()?.querySelector(".sq-kebab"),
  // scroll the open list so a row is in view (the take then clicks it)
  reveal: (text) => UI.ddItem(text)()?.scrollIntoView({ block: "nearest" }),
  find: vis(".sq-find"),
  opt: (text) => vis(".sq-find .cell-mode-option", text),   // Find / Show choices
  grow: "#sq_grow",
  growRow: () => document.querySelector("#sq_grow")?.closest(".sq-prow"),
  settings: vis(".sq-collapse-head", "Settings"),
  prow: (name) => () => [...document.querySelectorAll(".sq-prow")]
    .filter((e) => e.offsetParent !== null).find((e) => e.querySelector(".sq-prow-name")?.textContent.trim().startsWith(name)),
  sw: (name) => () => UI.prow(name)()?.querySelector(".sq-switch-track"),
  pixel: ".sq-page-foot .sq-foot-meta",
  primary: ".sq-page-foot .sq-button.is-primary",
  body: ".sq-page-body",
  // scroll the page's body so an element sits in view
  scrollTo: (sel, block = "center") => () => {
    const e = typeof sel === "function" ? sel() : document.querySelector(sel);
    e?.scrollIntoView({ block });
  },
  // Manage models (the window "Add models…" opens)
  mm: ".sq-mm",
  mmItem: (text) => vis(".sq-mm-item", text),
  mmLicence: vis(".sq-mm-licence"),
  mmTick: vis(".sq-mm .sq-check"),
  mmInstall: vis(".sq-mm-go .sq-button"),
  mmClose: '.sq-mm [aria-label="Close"]',
  // Preview
  hero: "button.sq-hero-button",
  item: ".sq-item",
  autoOpt: vis("button.sq-opt-go", "Auto-optimize"),
  fineTune: vis("button.sq-opt-go", "Fine-tune"),
  gridUse: vis(".sq-grid-actions .sq-button.is-primary"),
  gridSuggested: () => document.querySelector(".sq-grid-tag.is-suggested")?.closest(".sq-grid-frame"),
  grid: ".sq-grid",
  // Run
  save: ".sq-save",
  saveFiles: ".sq-save-files",
  device: vis(".sq-prow.is-fixed", "This computer"),
  // Review
  hero2: ".sq-hero",
  files: () => document.querySelector(".sq-file")?.closest(".sq-card"),
  next: ".sq-next",
  revert: vis(".sq-page button", "Revert"),
  fold: ".sq-page-head .sq-icon-button",
  unfold: ".sq-page-tab",
  opacity: "#cell_layer_opacity",
  drawBar: "#sq_edit_bar",
};

// a page point beside an element: its own centre shifted by (dx, dy) px
const off = (sel, dx, dy) => () => {
  const e = typeof sel === "function" ? sel() : document.querySelector(sel);
  if (!e) return null;
  const r = e.getBoundingClientRect();
  return [r.left + r.width / 2 + dx, r.top + r.height / 2 + dy];
};
const key = (t, k, cap) => [t, { do: "key", key: k, cap: cap || k.toUpperCase() }];

// the corner chapter label: "<label> · <chapter> · k of N", bottom left (the step page
// holds the top right)
function hud(label, total, chapters, duration, off) {
  return { at: "bottom-left", off, label, from: chapters[0][0] - 0.5, to: duration + 5, total,
           chapters: chapters.map(([t, , name]) => [t, name]),
           progress: (s) => { let k = 0; for (const [t, n] of chapters) if (s >= t) k = n; return k; } };
}
const LABEL = "Segment & Quantify", N = 4;

// The look, in raw 16-bit units (C34's own percentiles; scenes/make_assets.py draws the same)
const HOECHST = ["Hoechst", "#3a5596", [2000, 14000]];
const PANCK = ["Pan-CK", "#2ee86b", [600, 7000]];
const CD45 = ["CD45", "#ff2b2b", [1600, 9000]];
const LOOK = [HOECHST, PANCK, CD45];

// Fields, in full-resolution image px [cx, cy, visible width]: the whole section; the
// tumour edge the preview is made on (glands top right, stroma and immune cells below).
const WHOLE = [1033, 1033, 3110];
const EDGE = [1560, 1020, 1500];
const CLOSE = [1640, 1080, 460];      // a close-up at the tumour edge: epithelium and stroma
const mmss = (ms) => { const s = Math.round(ms / 1000); return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`; };

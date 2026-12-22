// Shared by every app take of the Figure Builder video (stage_take.sh puts it in front of
// each take's storyboard). Cursor targets in the real viewer, dock and Figure Canvas, by
// the ids and data-roles their templates build (README lists them); a function that
// returns an element or a page point [x, y] is a target too (pv.js centreOf).

// the first VISIBLE element matching a selector, optionally holding some text
const vis = (sel, text) => () => [...document.querySelectorAll(sel)]
  .find((e) => e.offsetParent !== null && e.getBoundingClientRect().width > 0
    && (!text || (text instanceof RegExp ? text.test(e.textContent.trim()) : e.textContent.trim().includes(text))));

const UI = {
  // ---- viewer
  toolsMenu: "#navbarToolsDropdown",
  toolsFb: 'a.dropdown-item[data-tool="figure_builder"]',
  dock: ".fb-dock",
  orb: '.fb-dock [data-role="orb"]',
  strip: '[data-guide="figure_builder.captures"]',
  // a capture in the dock's strip, by its number (1 = the first taken)
  capture: (k) => () => [...document.querySelectorAll(".fb-strip-item")]
    .find((e) => e.querySelector(".fb-strip-index")?.textContent.trim() === String(k)),
  canvasBtn: '.fb-dock [data-role="canvas"]',
  createNew: vis("button", "Create new figure"),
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

  // ---- Figure Canvas
  title: "#fb_title",
  assetsTab: "#fb_tab_assets",
  binAll: vis('button[data-role="all"]'),
  binNone: vis('button[data-role="none"]'),
  // an Assets card, by its place in the list (0 = first)
  card: (i) => () => [...document.querySelectorAll(".fb-bin-card")].filter((e) => e.offsetParent !== null)[i],
  // the Assets card whose size line says it (the overview is the only wide one)
  cardWide: () => [...document.querySelectorAll(".fb-bin-card")].filter((e) => e.offsetParent !== null)
    .find((e) => parseFloat(e.querySelector(".fb-bin-meta")?.textContent || "0") > 400),
  addToPage: vis('button[data-role="add"]'),
  layouts: "#fb_menu_layouts",
  layout: (key) => vis(`.fb-layout-tile[data-act="layout:${key}"]`),
  annotate: "#fb_menu_annotate",
  menuItem: (act) => vis(`.fb-menu-item[data-act="${act}"]`),
  section: (name) => vis("button.fb-io-headbtn", name),
  newLabel: "#fb_image_new_label",
  choice: (text) => vis(".fb-choice-option", text),
  addLabel: vis('[data-act="add_label"]'),
  scaleLength: vis("input[aria-label='Scale bar length'], input[title='Scale bar length']"),
  labelSize: vis('input[data-field="new_label_size"]'),
  lineWidth: vis("#fb_line_width"),
  shapeWidth: vis("#fb_shape_width"),
  quickEdit: vis('button[data-act="quick_edit"]'),
  openViewer: vis('button[data-act="viewer"]'),
  rendering: vis("button", /^Rendering/),
  copyRendering: vis('[data-act="copy_rendering"]'),
  applyRendering: vis('[data-act="apply_rendering"]'),
  // Quick Edit
  qeAdd: "#fbqe_add_channel_button",
  qeLastName: () => [...document.querySelectorAll("#fbqe_channel_slot_list .channel-slot")].pop()
    ?.querySelector(".marker-combobox-input"),
  qeOption: (name) => () => [...document.querySelectorAll(".marker-combobox-menu.is-open .marker-combobox-option")]
    .find((e) => e.textContent.trim() === name),
  qeHigh: "#fb_quickedit_contrast input.is-high",
  qeDone: "#fb_quickedit_done",
  // viewer, editing a panel
  editUpdate: vis('[data-role="editUpdate"]'),
  cellMode: (m) => `#cell_mode_${m}`,
  preview: "#fb_preview",
  backToEditing: vis("button", "Back to editing"),
  exportOpen: "#fb_export_open",
  exportFormat: "#fb_export_format",
  exportDpi: "#fb_export_dpi",
  exportStart: "#fb_export_start",
  download: "#fb_export_download",
  exportStatus: "#fb_export_status",
  inspector: '[data-guide="figure_builder.inspector"]',
  // the page's panels in reading order (A, B, C, D)
  panels: () => [...document.querySelectorAll(".fb-panel")].filter((e) => e.offsetParent !== null)
    .sort((a, b) => { const p = a.getBoundingClientRect(), q = b.getBoundingClientRect();
      return Math.abs(p.top - q.top) > 8 ? p.top - q.top : p.left - q.left; }),
  // a point in a panel, as fractions of its width and height
  inPanel: (k, fx, fy) => () => {
    const e = UI.panels()[k];
    if (!e) return null;
    const r = e.getBoundingClientRect();
    return [r.left + r.width * fx, r.top + r.height * fy];
  },
};

// a real drag: to the start, press, carry along the points, let go. `path` is one
// target or a list of them (image points from UI.at, page points, selectors).
function drag(t, from, path, { move = 0.8, carry = 1.1 } = {}) {
  const pts = Array.isArray(path) && typeof path[0] !== "number" ? path : [path];
  const step = carry / pts.length;
  // OpenSeadragon sometimes takes no pointer capture on the press (two drafts of the same
  // storyboard disagreed): the moves then go to a child canvas, no canvas-drag fires and
  // the frame stays a 1 px dot. So: note whether anything takes the pointer on the press
  // (the frame's own body does, for a move), and when nothing did, capture for the viewer.
  const cues = [[t, { do: "move", to: from, dur: move }],
    [t + move + 0.1, { do: "call", fn: () => {
      window.__pvCaptured = false;
      document.addEventListener("gotpointercapture", () => { window.__pvCaptured = true; }, { capture: true, once: true });
    } }],
    [t + move + 0.15, { do: "down" }],
    [t + move + 0.2, { do: "call", fn: () => {
      const el = window.__plexora?.seaDragonViewer?.viewer?.innerTracker?.element;
      try { if (el && !window.__pvCaptured) el.setPointerCapture(1); } catch (e) { /* no active pointer */ }
    } }]];
  pts.forEach((p, i) => cues.push([t + move + 0.25 + i * step, { do: "move", to: p, dur: step }]));
  cues.push([t + move + 0.3 + carry, { do: "up" }]);
  return cues;
}
// a page point beside an element: its own centre shifted by (dx, dy) px
const off = (sel, dx, dy) => () => {
  const e = typeof sel === "function" ? sel() : document.querySelector(sel);
  if (!e) return null;
  const r = e.getBoundingClientRect();
  return [r.left + r.width / 2 + dx, r.top + r.height / 2 + dy];
};
// a key pressed with its keycap shown
const key = (t, k, cap) => [t, { do: "key", key: k, cap: cap || k.toUpperCase() }];

// the corner chapter label: "<label> · <chapter> · k of N", bottom left: the dock (viewer)
// and the Export button (canvas) hold the top right
function hud(label, total, chapters, duration, off) {
  return { at: "bottom-left", off, label, from: chapters[0][0] - 0.5, to: duration + 5, total,
           chapters: chapters.map(([t, , name]) => [t, name]),
           progress: (s) => { let k = 0; for (const [t, n] of chapters) if (s >= t) k = n; return k; } };
}
const LABEL = "Figure Builder", N = 6;

// The look, in raw 16-bit units (C34's own percentiles; scenes/make_assets.py draws the same)
const HOECHST = ["Hoechst", "#3a5596", [2000, 14000]];
const PANCK = ["Pan-CK", "#2ee86b", [600, 7000]];
const CD8 = ["CD8a", "#ff2b2b", [450, 3600]];
const LOOK = [HOECHST, PANCK, CD8];

// The fields, in full-resolution image px [x, y, w] (scenes.html F holds the same):
// the whole section; the tumour edge (177 epithelial + 63 CD8 T cells in 560 px); the
// stroma beside it (125 CD8 T cells, almost no epithelium).
const FIELDS = { edge: [1460, 820, 560], stroma: [1140, 1140, 560] };
const corner = ([x, y, w], fx, fy) => UI.at(x + w * fx, y + w * fy);

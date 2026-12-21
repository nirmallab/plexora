// Shared by every app take of the Cell Explorer video (stage_take.sh puts it in front of
// each take's storyboard). Cursor targets in the real Cell Explorer panel, found by the
// ids its template and legend build (README lists them); a function that returns a
// page point [x, y] is a target too (pv.js centreOf).
const UI = {
  toolsMenu: "#navbarToolsDropdown",
  toolsCex: 'a.dropdown-item[data-tool="cell_explorer"]',
  setupContinue: () => [...document.querySelectorAll("dialog[open] button")].find((b) => /^Continue$/.test(b.textContent.trim())),
  column: "#cell_explorer_variable button",
  // the open column list's row for a column (searchableSelect options, visible ones only)
  option: (name) => () => [...document.querySelectorAll('[role="option"]')]
    .filter((e) => e.offsetParent !== null).find((e) => e.textContent.trim().startsWith(name)),
  row: (name) => () => [...document.querySelectorAll("#cell_explorer_legend .cex-row")]
    .find((r) => r.querySelector(".cex-label")?.textContent.trim() === name),
  // scroll the open list so a column's row is in view (the take then clicks it)
  reveal: (name) => UI.option(name)()?.scrollIntoView({ block: "nearest" }),
  rowLabel: (name) => () => UI.row(name)()?.querySelector(".cex-label"),
  swatch: (name) => () => UI.row(name)()?.querySelector(".channel-color-swatch"),
  swatchOption: (label) => () => [...document.querySelectorAll(".color-swatch-popover.is-open .color-swatch-option")]
    .find((b) => b.title === label),
  showAll: "#cell_explorer_show_all",
  hideAll: "#cell_explorer_hide_all",
  searchToggle: "#cell_explorer_search_toggle",
  search: "#cell_explorer_search",
  legend: "#cell_explorer_legend_section",
  summary: "#cell_explorer_toolbar",
  footer: "#cell_explorer_footer",
  mode: (m) => `#cell_mode_${m}`,                       // none | centroids | outlines | filled
  modes: "#cell_display_control",
  opacity: "#cell_layer_opacity",
  opacityRow: "#cell_layer_opacity_row",
  override: "#cell_explorer_override",
  treatAs: (kind) => `.cex-override-option[data-kind="${kind}"]`,   // categorical | continuous
  ramp: "#cell_explorer_continuous",
  // the colour bar's two handles, low and high
  handle: (k) => () => document.querySelectorAll("#cell_explorer_continuous .gradient-range-track [role=slider]")[k],
  paletteBtn: "#cell_explorer_continuous button[title^='Palette']",
  palette: (label) => () => [...document.querySelectorAll("#cell_explorer_continuous .gradient-palette-row button")]
    .find((b) => (b.title || b.getAttribute("aria-label") || "").startsWith(label)),
  openRoi: "#cell_explorer_open_roi",
  card: ".cex-roi-card",
  useSelection: () => [...document.querySelectorAll(".cex-roi-card button")].find((b) => b.textContent.trim() === "Use as selection"),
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
  cex: () => window.__plexora?.plugins?.get?.("cell_explorer")?.sidebarController,
  // the Image card folded, so the tool panels have the sidebar
  imageCardFolded() {
    const c = document.querySelector('[data-layer-card="__image__"]');
    if (c && !c.classList.contains("is-collapsed")) c.querySelector(".layer-card-header")?.click();
  },
  async mode0(m) { document.querySelector(`#cell_mode_${m}`)?.click(); },
};

// a real drag: to the start, press, carry along the points, let go. `path` is one
// target or a list of them (image points from UI.at, page points, selectors).
function drag(t, from, path, { move = 0.8, carry = 1.1 } = {}) {
  const pts = Array.isArray(path) && typeof path[0] !== "number" ? path : [path];
  const step = carry / pts.length;
  const cues = [[t, { do: "move", to: from, dur: move }], [t + move + 0.15, { do: "down" }]];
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

// the corner chapter label: "<label> · <chapter> · k of N"
function hud(label, total, chapters, duration) {
  return { label, from: chapters[0][0] - 0.5, to: duration + 5, total,
           chapters: chapters.map(([t, , name]) => [t, name]),
           progress: (s) => { let k = 0; for (const [t, n] of chapters) if (s >= t) k = n; return k; } };
}
const LABEL = "Cell Explorer", N = 8;

// The look, in raw 16-bit units (C34's own percentiles)
const HOECHST = ["Hoechst", "#3a5596", [2000, 14000]];
const CD8 = ["CD8a", "#ff2b2b", [450, 3600]];

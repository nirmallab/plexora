// Shared by every app take of the ROI video (stage_take.sh puts it in front of each
// take's storyboard). Cursor targets in the real ROI panel and draw bar, found by the
// ids the ROI plugin builds (README lists them); a function that returns a page point
// [x, y] is a target too (pv.js centreOf).
const UI = {
  toolsMenu: "#navbarToolsDropdown",
  toolsRoi: 'a.dropdown-item[data-tool="roi"]',
  setupContinue: () => [...document.querySelectorAll("dialog[open] button")].find((b) => /^Continue$/.test(b.textContent.trim())),
  catName: "#roi_category_name",
  // the list is flat: a category's row (.roi-cat), then its ROIs' rows (.roi-item)
  row: (kind, name) => [...document.querySelectorAll(`#roi_category_list .roi-${kind}`)]
    .find((r) => r.querySelector(".roi-row-label")?.textContent.trim() === name),
  cat: (name) => () => UI.row("cat", name),
  catLabel: (name) => () => UI.row("cat", name)?.querySelector(".roi-row-label"),
  item: (name) => () => UI.row("item", name),
  itemLabel: (name) => () => UI.row("item", name)?.querySelector(".roi-row-label"),
  inItem: (name, sel) => () => UI.row("item", name)?.querySelector(sel),
  tool: (t) => `#roi_tool_${t}`,
  magicTool: (t) => `.plx-draw-bar-mode[data-magic-tool="${t}"]`,
  magicMode: (m) => `.plx-magic-mode.is-${m}`,          // new | add (Extend) | remove (Subtract)
  done: ".plx-draw-bar-done",
  importBtn: "#roi_import_button",
  exportBtn: "#roi_export_button",
  mapCells: "#roi_map_to_cells",
  dialogBtn: (label) => () => [...document.querySelectorAll("dialog[open] button")]
    .find((b) => b.textContent.trim() === label),
  // the open menu's item (a closed menu can stay in the page, hidden: take the visible one)
  menuItem: (label) => () => [...document.querySelectorAll('.roi-menu [role^="menuitem"], .roi-menu button, .plx-menu [role^="menuitem"], .plx-menu button')]
    .filter((e) => e.offsetParent !== null && e.getBoundingClientRect().width > 0)
    .reverse().find((e) => (e.getAttribute("aria-label") || e.innerText || "").trim().startsWith(label)),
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
  // the Image card folded, so the ROI panel has the sidebar
  imageCardFolded() {
    const c = document.querySelector('[data-layer-card="__image__"]');
    if (c && !c.classList.contains("is-collapsed")) c.querySelector(".layer-card-header")?.click();
  },
  roi: () => window.__plexora?.plugins?.get?.("roi")?.sidebarController,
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
// clicks at each point in turn (a polygon's corners): a move, then a click
function corners(t, pts, { move = 0.55, gap = 0.25 } = {}) {
  const cues = [];
  pts.forEach((p, i) => {
    const t0 = t + i * (move + gap);
    cues.push([t0, { do: "move", to: p, dur: move }], [t0 + move + 0.05, { do: "click" }]);
  });
  return cues;
}

// the corner chapter label: "<part> · <chapter> · k of N"
function hud(label, total, chapters, duration) {
  return { label, from: chapters[0][0] - 0.5, to: duration + 5, total,
           chapters: chapters.map(([t, , name]) => [t, name]),
           progress: (s) => { let k = 0; for (const [t, n] of chapters) if (s >= t) k = n; return k; } };
}
const P1 = "Draw ROIs", P2 = "Magic select, import, export";

// The look, in raw 16-bit units (C34's own percentiles)
const HOECHST = ["Hoechst", "#3a5596", [2000, 14000]];
const PANCK = ["Pan-CK", "#ff2b2b", [300, 4500]];
// Part 1: Pan-CK green and dimmer (red [300, 4500] was far too hot in whole-field views).
const PANCK_G = ["Pan-CK", "#2ee86b", [600, 7000]];

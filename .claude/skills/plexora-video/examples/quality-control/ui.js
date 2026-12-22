// Shared by every app take of the Quality Control video (stage_take.sh puts it in front of
// each take's storyboard). Cursor targets in the real QC panel, by the ids its template
// builds (README lists them); a function that returns an element or a page point [x, y]
// is a target too (pv.js centreOf).

// the first VISIBLE element matching a selector, optionally holding some text
const vis = (sel, text) => () => [...document.querySelectorAll(sel)]
  .find((e) => e.offsetParent !== null && e.getBoundingClientRect().width > 0
    && (!text || (text instanceof RegExp ? text.test(e.textContent.trim()) : e.textContent.trim().includes(text))));

const UI = {
  toolsMenu: "#navbarToolsDropdown",
  toolsQc: 'a.dropdown-item[data-tool="qc"]',
  setupContinue: () => [...document.querySelectorAll("dialog[open] button")].find((b) => /^Continue$/.test(b.textContent.trim())),
  dialogBtn: (label) => () => [...document.querySelectorAll("dialog[open] button")].find((b) => b.textContent.trim() === label),
  panel: '[data-guide="qc.panel"]',
  tool: (k) => `#qc_tool_${k}`,                 // reg | blur | art | stain | seg | roi
  head: (k) => `#qc_tool_${k} .qc-tool-head`,
  run: (k) => `#qc_${k}_run`,
  fold: (k) => `#qc_${k}_fold`,
  summary: (k) => (k === "roi" ? "#qc_summary" : `#qc_${k}_summary`),
  blurHeat: "#qc_blur_view_heat",
  blurRow: "#qc_blur_list .qc-blur-row",
  blurSlider: "#qc_blur_list .qc-blur-slider",
  artCat: (key) => `#qc_art_cats .qc-art-cat[data-key="${key}"]`,
  artCats: "#qc_art_cats",
  artEdit: "#qc_art_edit",
  segTab: (t) => `#qc_seg_tab_${t}`,            // errors | size
  segRows: (t) => `#qc_seg_rows_${t}`,
  addRoi: "#qc_add_roi",
  strictness: "#qc_strictness",
  preset: (p) => `#qc_strictness button[data-preset="${p}"]`,
  tree: "#qc_tree",
  // a tree row by its key (g:regions, c:<category>, r:<roi>, q:<category>, k:<reason>)
  row: (key) => () => [...document.querySelectorAll("#qc_tree .qc-row")].find((r) => r.dataset.key === key),
  rowStarts: (prefix) => () => [...document.querySelectorAll("#qc_tree .qc-row")].find((r) => r.dataset.key.startsWith(prefix)),
  rowText: (text) => () => [...document.querySelectorAll("#qc_tree .qc-row")]
    .find((r) => (r.querySelector(".qc-row-text")?.textContent || "").startsWith(text)),
  more: (rowFn) => () => rowFn()?.querySelector(".qc-row-more"),
  label: (rowFn) => () => rowFn()?.querySelector(".qc-row-label"),
  download: "#qc_download",
  // the open QC menu, and one of its items by the start of its label
  menu: () => [...document.querySelectorAll(".qc-menu")].filter((m) => m.offsetParent !== null).pop() || null,
  menuItem: (label) => () => [...document.querySelectorAll(".qc-menu .qc-menu-item")]
    .filter((e) => e.offsetParent !== null).find((e) => e.textContent.trim().startsWith(label)),
  drawTool: (t) => `#qc_draw_tool_${t}`,
  drawDone: "button[data-state=done]",
  drawBar: () => document.querySelector("#qc_draw_tool_pan")?.closest(".plx-draw-bar") || null,
  aiButton: () => [...document.querySelectorAll("button")].find((b) => /^\s*AI\s*$/.test(b.textContent) && b.offsetParent),
  aiBlock: () => [...document.querySelectorAll(".plx-ai-launcher *")].find((e) => e.children.length > 1
    && /^AI Quality Control/.test(e.textContent.trim()) && e.getBoundingClientRect().height < 200),
  aiQcButton: () => [...document.querySelectorAll(".plx-ai-launcher button")].find((b) => b.textContent.trim() === "QC with Plexora AI"),
  // a page point on the image, from full-resolution image px
  at: (x, y) => () => {
    const v = window.__plexora?.seaDragonViewer?.viewer;
    const item = v?.world?.getItemAt(0);
    if (!item) return null;
    const p = item.imageToViewerElementCoordinates(new OpenSeadragon.Point(x, y));
    const r = v.element.getBoundingClientRect();
    return [r.left + p.x, r.top + p.y];
  },
  qc: () => window.__plexora?.plugins?.get?.("qc")?.sidebarController || null,
  // the starting rows of a take: name, colour, raw window, on/off; then which row is selected
  async channels(h, list, selected = 0) {
    await h.sb.applyLaunchChannels(list.map(([name, color, range, on = true]) =>
      ({ name, color: color || undefined, range: range || undefined, enabled: on })), { silent: true });
    h.sb.selectSlot(selected, { enable: false });
  },
  // the Image card folded, so the QC panel has the sidebar
  imageCardFolded() {
    const c = document.querySelector('[data-layer-card="__image__"]');
    if (c && !c.classList.contains("is-collapsed")) c.querySelector(".layer-card-header")?.click();
  },
  // a QC section open (or shut), the way its chevron does it
  section(k, open = true) {
    const t = document.querySelector(`#qc_tool_${k}`);
    if (t && (t.getAttribute("data-open") === "true") !== open) document.querySelector(`#qc_${k}_fold`)?.click();
  },
  // QC hides every region category on each page load (its eyes bring them back): a take
  // that reviews regions shows them, as the user would with the category's eye
  showRegions() {
    const q = UI.qc();
    if (!q?.hidden) return;
    const keys = [...q.hidden].filter((k) => k.startsWith("c:") || k === "g:regions");
    if (keys.length && q.show(...keys)) q.redraw();
  },
  // A check's run time as the server recorded it (summary.timing.total_s), into
  // PV.state.runS[check] for a caption. Not the wait the recorder held: at DSF 3 a frame
  // takes about a second of wall time, so a job is often done before its wait cue.
  runTime: (check) => async () => {
    const ds = UI.qc()?.ctx?.datasource || "sample_01";
    const r = await (await fetch(`/plugins/qc/${check}?project=${encodeURIComponent(ds)}`)).json();
    const t = check === "blur" ? r.blur_qc?.results?.[0]?.summary?.timing
      : check === "artifacts" ? r.artifacts_qc?.results?.timing
      : r.segmentation_qc?.summary?.timing;
    PV.state.runS = { ...(PV.state.runS || {}), [check]: t?.total_s ?? null };
  },
  // "1.7 s" / "17 s" for a caption; "" when no time was recorded
  secs: (check, digits = 0) => {
    const v = PV.state.runS?.[check];
    return v == null ? "" : `${v.toFixed(digits)} s`;
  },
  // every tree row unfolded
  treeOpen() {
    for (let i = 0; i < 12; i++) {
      const c = document.querySelector("#qc_tree .qc-row.is-collapsed > .qc-row-chevron");
      if (!c) break;
      c.click();
    }
  },
  // the cell mode the shot wants (QC turns outlines on whenever its panel reloads), and
  // the outline opacity; call from a track, every frame
  cellMode(mode) {
    const btn = document.querySelector(`[data-cell-mode="${mode}"]`);
    if (btn && btn.getAttribute("aria-checked") !== "true" && !btn.disabled) btn.click();
  },
};

// a real drag: to the start, press, carry along the points, let go. `path` is one
// target or a list of them (image points from UI.at, page points, selectors).
// OpenSeadragon sometimes takes no pointer capture on a recorded press: when nothing
// took the pointer, capture it for the viewer (examples/figure-builder/ui.js).
function drag(t, from, path, { move = 0.8, carry = 1.1 } = {}) {
  const pts = Array.isArray(path) && typeof path[0] !== "number" ? path : [path];
  const step = carry / pts.length;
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
const key = (t, k, cap) => [t, { do: "key", key: k, cap: cap || k.toUpperCase() }];

// The hover card held still: OSD reports a "leave" for a pointer that has not moved and
// the card's clear() takes it down between frames. During [t0, t1) the card is resolved
// at the image point every frame; call from a track.
function holdHover(s, spans) {
  const q = UI.qc(), hv = q?.hover;
  if (!hv) return;
  const cur = spans.find(([t0, t1]) => s >= t0 && s < t1);
  if (cur) {
    if (!hv.__pvClear) { hv.__pvClear = hv.clear; hv.clear = () => {}; }
    const p = UI.at(cur[2], cur[3])();
    if (p) {
      const v = window.__plexora.seaDragonViewer.viewer, cr = v.canvas.getBoundingClientRect();
      hv.position = new OpenSeadragon.Point(p[0] - cr.left, p[1] - cr.top);
      hv.resolve();
    }
    PV.state.hovering = true;
  } else if (PV.state.hovering) {
    if (hv.__pvClear) { hv.clear = hv.__pvClear; delete hv.__pvClear; }
    hv.clear();
    PV.state.hovering = false;
  }
}

// the corner chapter label: "Quality Control · <chapter> · k of N"
function hud(label, total, chapters, duration) {
  return { label, from: chapters[0][0] - 0.5, to: duration + 5, total,
           chapters: chapters.map(([t, , name]) => [t, name]),
           progress: (s) => { let k = 0; for (const [t, n] of chapters) if (s >= t) k = n; return k; } };
}
const LABEL = "Quality Control", N = 5;
const CH = ["", "Open", "Run the checks", "Review the findings", "Mark what they miss", "Leave out and export"];

// The look, in raw 16-bit units (C39's own percentiles: Hoechst p5 3136, p50 6889, p99.9 17956)
const HOECHST = ["Hoechst", "#3a6fd8", [3800, 16000]];
const PD1 = ["PD-1", "#ff2b2b", [300, 2600]];

// Places, full-resolution image px [x, y, visible width]
const PLACES = {
  whole: [1029, 1029, 3080],
  debris: [1839, 358, 520],               // the Artifact Detector's debris (PD-1), bbox 1801-1877, 306-411
  arc: [1560, 700, 1700],                 // the bright arc the user marks by hand
  arcClose: [1430, 640, 760],
};
// the freehand outline drawn round the arc (image px)
const ARC = [[1720, 40], [1500, 130], [1290, 430], [1285, 700], [1345, 935], [1440, 1110], [1560, 1300],
             [1680, 1330], [1600, 1060], [1485, 820], [1492, 456], [1672, 195], [1860, 150], [1830, 40], [1720, 40]];

// Shared by every take of the notebook tour (stage_take.sh puts it in front of each take's
// storyboard): the targets in the Single-cell analysis notebook (plugins/scimap/static),
// the HUD, and small helpers. A target is a selector, or a function returning an element
// or a page point [x, y] (pv.js centreOf).

// the first VISIBLE element matching a selector, optionally holding some text
const vis = (sel, text) => () => [...document.querySelectorAll(sel)]
  .find((e) => e.offsetParent !== null && e.getBoundingClientRect().width > 0
    && (!text || (text instanceof RegExp ? text.test(e.textContent.trim()) : e.textContent.trim().includes(text))));
// a step (section.sm-cell) by its title; the last one with that title
const stepEl = (title) => [...document.querySelectorAll(".sm-cell[data-cell]")]
  .filter((c) => c.querySelector(".sm-cell-title")?.textContent.trim() === title).pop();
const inStep = (title, sel, text) => () => {
  const c = stepEl(title);
  return c && [...c.querySelectorAll(sel)].find((e) => e.offsetParent !== null && (!text || e.textContent.trim().includes(text)));
};

const UI = {
  // ---- the viewer (take 10)
  toolsMenu: "#navbarToolsDropdown",
  toolsScimap: () => [...document.querySelectorAll(".dropdown-menu.show a, .dropdown-menu.show button")]
    .find((a) => /Single-cell analysis/.test(a.textContent)),
  // ---- Prepare data (scimapSetup.js)
  next: vis("main.sm-setup button", /^Next/),
  prepare: vis("main.sm-setup button", /^Prepare data/),
  summary: vis("main.sm-setup section, main.sm-setup .sm-card", "Summary"),
  cellsRow: () => [...document.querySelectorAll("main.sm-setup *")].find((e) => e.children.length === 0 && /^18,665$/.test(e.textContent.trim())),
  // ---- the chooser and Guided (scimapWorkflow.js)
  modeCard: (m) => `button.sm-mode-card[data-mode="${m}"]`,
  modeDialog: () => document.querySelector("button.sm-mode-card")?.closest("dialog") || document.querySelector(".sm-mode-cards"),
  wfSteps: () => document.querySelector(".sm-wf-step")?.parentElement,
  toCustom: vis("aside.sm-sidebar button", /Switch to Custom analysis/),
  // ---- the left bar (scimapWorkspace.js paintToolList)
  side: "aside.sm-sidebar",
  search: "aside.sm-sidebar label.sm-search",
  searchInput: "aside.sm-sidebar label.sm-search input",
  tool: (id) => `button.sm-tool[data-tool="${id}"]`,
  group: (name) => vis("aside.sm-sidebar .sm-tools-group", new RegExp("^" + name + "$")),
  fold: "button.sm-tools-fold",
  foldBody: ".sm-tools-fold-body",
  library: "button.sm-lib-link",
  libraryDialog: () => document.querySelector("dialog[open]"),
  collapse: "aside.sm-sidebar .sm-side-head .sm-icon-btn",
  tip: ".plx-tooltip.is-shown .plx-tooltip-bubble",
  // ---- steps (scimapCells.js)
  step: (title) => () => stepEl(title),
  head: (title) => () => stepEl(title)?.querySelector(".sm-cell-head"),
  run: (title) => inStep(title, ".sm-stepbar [data-run]"),
  more: (title) => inStep(title, "button, summary", "More settings"),
  form: (title) => () => stepEl(title)?.querySelector("form, .sm-form, .sm-cell-body"),
  result: (title) => () => stepEl(title)?.querySelector(".sm-result"),
  plot: (title) => () => stepEl(title)?.querySelector(".sm-result .js-plotly-plot, .sm-result canvas, .sm-result svg"),
  read: (title) => () => stepEl(title)?.querySelector("p.sm-read-line") || stepEl(title)?.querySelector(".sm-result-text, .sm-headline"),
  state: (title) => inStep(title, ".sm-cell-head .sm-state-btn"),
  version: (title) => inStep(title, ".sm-cell-head .sm-version"),
  menuBtn: (title) => inStep(title, ".sm-cell-head button[aria-label='Step menu']"),
  cog: (title) => inStep(title, ".sm-cell-head .sm-cog"),
  del: (title) => inStep(title, ".sm-cell-head .sm-cell-x"),
  chev: (title) => inStep(title, ".sm-cell-head button[aria-label$='step']"),
  foot: (title, text) => inStep(title, ".sm-result button, .sm-cell-foot button", text),
  menu: () => [...document.querySelectorAll(".sm-menu, [role=menu]")].find((m) => m.offsetParent !== null),
  menuItem: (text) => () => [...document.querySelectorAll(".sm-menu button, [role=menu] button, [role=menuitem]")]
    .find((b) => b.offsetParent !== null && b.textContent.trim().startsWith(text)),
  pop: () => [...document.querySelectorAll(".sm-popover, .sm-float, [role=dialog]:not(dialog)")].find((m) => m.offsetParent !== null),
  // ---- the title bar
  title: "input.sm-title-input",
  runAll: vis(".sm-titlebar button", "Run all"),
  collapseAll: vis(".sm-titlebar button", /Collapse all|Expand all/),
  // ---- the plot sidebar (scimapInspector.js)
  insp: () => document.querySelector(".sm-insp, aside.sm-inspector, .sm-insp-body")?.closest("aside") || document.querySelector(".sm-insp"),
  inspHead: () => document.querySelector(".sm-insp-head, .sm-insp-title")?.parentElement,
  card: (id) => `.sm-insp-card[data-view="${id}"]`,
  cards: ".sm-insp-cards",
  section: (name) => vis(".sm-insp button, .sm-insp summary, aside button", new RegExp("^" + name)),
  copyCall: "button[aria-label='Copy the SCIMAP Pro call']",
  fb: "button.sm-insp-fb",
  inspToggle: ".sm-insp-toggle",
  // ---- the top bar (scimapWorkspace.js header)
  chip: ".sm-proj-chip",
  saved: ".sm-saved",
  dataPick: ".sm-tbtn.is-data",
  viewData: vis("header.sm-header .sm-tbtn", "View data"),
  rois: vis("header.sm-header .sm-tbtn", "ROIs"),
  subsets: vis("header.sm-header .sm-tbtn", "Subsets"),
  save: "header.sm-header button[aria-label='Save data']",
  nbMenu: "header.sm-header .sm-nb-menu",
  viewer: vis("header.sm-header button", "Image viewer"),
  btn: (text, scope = "body") => vis(`${scope} button`, text),
};

// the HUD: "Notebook tour · <chapter> · k of 6", bottom left (the notebook keeps its
// top-right corner busy: Image viewer, the sidebar's title)
const CH = ["", "Open it", "The tools", "The steps", "Plot sidebar", "Top bar", "Save"];
function hud(k, duration, from = 0.4, off) {
  return { label: "Notebook tour", from: from - 0.5, to: duration + 5, total: 6, at: "bottom-left",
           chapters: [[from, CH[k]]], progress: () => k, ...(off ? { off } : {}) };
}

// scroll an element (the notebook's .sm-main) as a pure function of time: keys [[t, y]],
// eased between them; y may be a function returning a scrollTop (read once, at its key)
function scrollEl(sel, keys, dur = 0.8) {
  const memo = new Map();
  const at = (i) => { const y = keys[i][1]; if (typeof y !== "function") return y; if (!memo.has(i)) memo.set(i, y()); return memo.get(i); };
  return (s) => {
    const el = typeof sel === "function" ? sel() : document.querySelector(sel);
    if (!el) return;
    if (s < keys[0][0]) return;
    let y = at(0);
    for (let i = 1; i < keys.length; i++) {
      const [t] = keys[i];
      if (s <= t) break;
      const from = y, to = at(i);
      const e = Math.min(1, (s - t) / dur);
      y = from + (to - from) * (e < 0.5 ? 4 * e * e * e : 1 - Math.pow(-2 * e + 2, 3) / 2);
    }
    el.scrollTop = y;
  };
}
// the scrollTop that puts a step's head `top` px below the top of the notebook column
const stepTop = (title, top = 130) => () => {
  const m = document.querySelector(".sm-main"), c = stepEl(title);
  return c ? m.scrollTop + c.getBoundingClientRect().top - top : m.scrollTop;
};
// a page point beside an element: its own centre shifted by (dx, dy) px
const off = (sel, dx, dy) => () => {
  const e = typeof sel === "function" ? sel() : document.querySelector(sel);
  if (!e) return null;
  const r = e.getBoundingClientRect();
  return [r.left + r.width / 2 + dx, r.top + r.height / 2 + dy];
};
// a key press shown as a keycap (real key; Chrome's own keyboard)
const keycap = (t, key, cap) => [t, { do: "key", key, cap: cap || key }];

// Shared by every app take of "Load your data into the notebook" (stage_take.sh puts it in front
// of each take's storyboard): the targets on the start page (scimapStart.js), in Prepare data's
// setup (scimapSetup.js, scimapColumns.js, scimapPieces.js) and in the notebook, the HUD, and
// small helpers. A target is a selector, or a function returning an element or a page point [x, y].

// the first VISIBLE element matching a selector, optionally holding some text
const vis = (sel, text) => () => [...document.querySelectorAll(sel)]
  .find((e) => e.offsetParent !== null && e.getBoundingClientRect().width > 0
    && (!text || (text instanceof RegExp ? text.test(e.textContent.trim()) : e.textContent.trim().includes(text))));
// the innermost visible element whose own text is exactly `text`
const leaf = (text, scope = "body") => () => [...document.querySelectorAll(scope + " *")]
  .filter((e) => e.offsetParent !== null && e.textContent.trim() === text)
  .find((e) => ![...e.children].some((c) => c.textContent.trim() === text));
// a summary row on Review, by its label
const sumRow = (label) => () => [...document.querySelectorAll("main.sm-setup .sm-setup-sum-row")]
  .find((r) => r.textContent.trim().startsWith(label));
// a card of the setup (Kit.card: section.sm-kit-card) by its title text
const card = (title) => () => [...document.querySelectorAll("main.sm-setup .sm-kit-card, main.sm-setup section")]
  .filter((c) => c.offsetParent !== null).find((c) => (c.querySelector(".sm-kit-card-title, h2, h3, strong")?.textContent || "").trim().startsWith(title));
// a settings row of the setup (Kit.row: div.sm-kit-row) by the start of its text (its title)
const row = (title) => () => [...document.querySelectorAll("main.sm-setup .sm-kit-row")]
  .find((r) => r.offsetParent !== null && r.textContent.trim().startsWith(title));
// the nearest "up" container of the innermost visible element holding "text"
const near = (text, up, scope = "body") => () => {
  const e = [...document.querySelectorAll(scope + " *")].filter((x) => x.offsetParent !== null && x.textContent.includes(text))
    .find((x) => ![...x.children].some((c) => c.textContent.includes(text)));
  return e ? (up ? e.closest(up) || e : e) : null;
};

const UI = {
  // ---- Plexora's home (take 10)
  toolsMenu: "#navbarToolsDropdown",
  toolsScimap: () => [...document.querySelectorAll(".dropdown-menu.show a, .dropdown-menu.show button")]
    .find((a) => /Single-cell analysis/.test(a.textContent)),
  // ---- the start page (scimapStart.js)
  hero: ".sm-start-hero",
  startCard: "section.sm-start-card",
  path: "input.sm-start-input",
  field: ".sm-start-field",
  kind: () => document.querySelector(".sm-start-card-top .sm-ui-seg, .sm-start-card-top [role=radiogroup]") || document.querySelector(".sm-start-card-top")?.lastElementChild,
  folderKind: vis(".sm-start-card-top button", "Folder"),
  browse: "button.sm-start-browse",
  formats: "p.sm-start-formats",
  alt: ".sm-start-alt",
  openProject: vis(".sm-start-alt button", "Open project"),
  openDataset: vis(".sm-start-alt button", "Open dataset"),
  createDataset: vis(".sm-start-alt button", "Create dataset"),
  recent: "section.sm-start-recent",
  allNotebooks: "button.sm-start-link",
  found: ".sm-start-found",
  foundName: "input.sm-start-name",
  foundTables: ".sm-start-tables",
  foundRow: (name) => () => [...document.querySelectorAll(".sm-start-found .sm-start-table")].find((r) => r.textContent.includes(name)),
  foundTick: (name) => () => [...document.querySelectorAll(".sm-start-found .sm-start-table")].find((r) => r.textContent.includes(name))?.querySelector("button, [role=checkbox], .sm-kit-check, input") ,
  foundCount: ".sm-start-found-foot .sm-start-quiet",
  foundGo: () => document.querySelector(".sm-start-found-foot .sm-btn-primary"),
  foundNote: ".sm-start-found .sm-start-note",
  menu: () => [...document.querySelectorAll(".sm-menu, [role=menu]")].find((m) => m.offsetParent !== null),
  menuItem: (text) => () => [...document.querySelectorAll(".sm-menu button, [role=menu] button, [role=menuitem]")]
    .find((b) => b.offsetParent !== null && b.textContent.trim().startsWith(text)),
  // ---- the setup (scimapSetup.js)
  setup: "main.sm-setup",
  rail: "nav.sm-setup-rail",
  stepBtn: (id) => `[data-guide="setup.step:${id}"]`,
  head: () => document.querySelector("main.sm-setup .sm-setup-head, main.sm-setup .sm-kit-step-head") || leaf("Map the columns")(),
  next: vis("main.sm-setup button.sm-setup-go", /^Next/),
  go: "button.sm-setup-go",
  back: vis("main.sm-setup button, .sm-setup-foot button", /^Back/),
  foot: () => document.querySelector(".sm-setup-foot, main.sm-setup footer"),
  // Data
  projects: () => document.querySelector("main.sm-setup .is-projects"),
  prow: (p) => `.sm-setup-prow[data-project="${p}"]`,
  pick: (p) => `.sm-setup-prow[data-project="${p}"] .sm-setup-ptext`,
  pills: () => document.querySelector(".sm-setup-prow[data-project] .sm-kit-pill, .sm-setup-prow[data-project] [class*=pill]")?.closest("span[role=cell]") || null,
  statusCol: () => [...document.querySelectorAll(".sm-setup-prow.is-head span")].find((s) => s.textContent.trim() === "Status"),
  pickbar: ".sm-setup-pickbar",
  remove: ".sm-setup-pickbar button.is-danger",
  addProjects: "button.sm-setup-addbtn",
  addTable: () => [...document.querySelectorAll("main.sm-setup *")].find((e) => e.offsetParent && e.textContent.trim() === "Add another table")?.closest("section, .sm-setup-drop, div[class*=drop]"),
  samples: '[data-guide="setup.step:samples"]',
  samplesHead: '[data-guide="setup.step:samples"] .sm-kit-fold-head, [data-guide="setup.step:samples"] button',
  toastUndo: () => [...document.querySelectorAll("button")].find((b) => b.offsetParent && b.textContent.trim() === "Undo" && b.closest("[class*=toast]")),
  toast: () => [...document.querySelectorAll("[class*=toast]")].find((t) => t.offsetParent && /left the analysis/.test(t.textContent)),
  addColumn: vis(".sm-setup-samples button", "Add a column"),
  colName: "input.sm-meta-col",
  cellOf: (i) => `input.sm-meta-cell[data-r="${i}"][data-c="0"]`,
  importSheet: vis(".sm-setup-samples button", "Import CSV or Excel"),
  sheet: ".sm-meta",
  // Columns (scimapColumns.js)
  map: ".sm-cb-map",
  role: (r) => `.sm-cb-field[data-role="${r}"]`,
  roleSel: (r) => `.sm-cb-field[data-role="${r}"] button.sm-kit-select`,
  detect: vis("main.sm-setup button", /^Detect$/),
  detected: ".sm-cb-detected",
  pane: (k) => `section.sm-cb-pane.is-${k}`,
  item: (c) => `.sm-cb-item[data-col="${c}"]`,
  arrowToMarkers: "button.sm-cb-arrow[aria-label^='Move the selected metadata']",
  arrowToMeta: "button.sm-cb-arrow[aria-label^='Move the selected markers']",
  arrows: ".sm-cb-arrows",
  undo: vis("main.sm-setup button", /^Undo$/),
  reset: vis("main.sm-setup button", /^Reset$/),
  pixelCard: "main.sm-setup .is-pixel",
  pixel: "main.sm-setup .is-pixel input",
  // Review
  sum: (label) => sumRow(label),
  sumEdit: (label) => () => sumRow(label)()?.querySelector("button"),
  crumb: () => document.querySelector("main.sm-setup .sm-setup-crumb, main.sm-setup nav.sm-setup-rail.is-editing") || leaf("Review")()?.parentElement,
  cancel: vis(".sm-setup-foot button, main.sm-setup button", /^Cancel$/),
  done: vis(".sm-setup-foot button, main.sm-setup button", /^Done$/),
  close: "button.sm-setup-x",
  // the chooser (scimapWorkflow.js)
  modeCard: (m) => `button.sm-mode-card[data-mode="${m}"]`,
  modeDialog: () => document.querySelector("button.sm-mode-card")?.closest("dialog") || document.querySelector(".sm-mode-cards"),
  // the notebook
  step: (title) => () => [...document.querySelectorAll(".sm-cell[data-cell]")].filter((c) => c.querySelector(".sm-cell-title")?.textContent.trim() === title).pop(),
  prepBtn: () => [...document.querySelectorAll(".sm-cell[data-cell] button")].find((b) => b.offsetParent && b.textContent.trim() === "Prepare data"),
  dataSettings: "button.sm-data-settings",
  stepMenu: () => document.querySelector(".sm-cell[data-cell] .sm-cell-head button[aria-label='Step menu']"),
  dialog: () => [...document.querySelectorAll("dialog[open]")].pop(),
  btn: (text, scope = "body") => vis(`${scope} button`, text),
};

// the HUD: "Load your data · <chapter> · k of 5", bottom left (the notebook keeps its top-right corner busy)
const CH = ["", "The start page", "A CSV table", "An AnnData file", "Already in Plexora", "Change it later"];
function hud(k, duration, from = 0.4, off) {
  return { label: "Load your data", from: from - 0.5, to: duration + 5, total: 5, at: "bottom-left",
           chapters: [[from, CH[k]]], progress: () => k, ...(off ? { off } : {}) };
}

// scroll an element (the setup's main.sm-setup) as a pure function of time: keys [[t, y]], eased
// between them; y may be a function returning a scrollTop (read once, at its key)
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
// the scrollTop of main.sm-setup that puts an element `top` px below the top of the window
const scrollTo = (target, top = 140, sel = "main.sm-setup") => () => {
  const m = document.querySelector(sel), e = typeof target === "function" ? target() : document.querySelector(target);
  return e && m ? Math.max(0, m.scrollTop + e.getBoundingClientRect().top - top) : (m ? m.scrollTop : 0);
};
// a page point beside an element: its own centre shifted by (dx, dy) px
const off = (sel, dx, dy) => () => {
  const e = typeof sel === "function" ? sel() : document.querySelector(sel);
  if (!e) return null;
  const r = e.getBoundingClientRect();
  return [r.left + r.width / 2 + dx, r.top + r.height / 2 + dy];
};
// a page point at an element's left edge (+dx) and vertical centre
const leftOf = (sel, dx = 20) => () => {
  const e = typeof sel === "function" ? sel() : document.querySelector(sel);
  if (!e) return null;
  const r = e.getBoundingClientRect();
  return [r.left + dx, r.top + r.height / 2];
};
// a key press shown as a keycap (real key; Chrome's own keyboard)
const keycap = (t, key, cap) => [t, { do: "key", key, cap: cap || key }];
// wait until the setup shows a page (its rail's current step)
const onStep = (id) => () => document.querySelector(`[data-guide="setup.step:${id}"][aria-current="step"]`) !== null;
// setup(): open a page of the setup before frame 0 (a fresh browser opens it on Columns)
async function openStep(id) {
  for (let i = 0; i < 100 && !document.querySelector(`[data-guide="setup.step:${id}"]`); i++) await new Promise((r) => setTimeout(r, 100));
  const b = document.querySelector(`[data-guide="setup.step:${id}"]`);
  if (b && b.getAttribute("aria-current") !== "step") b.click();
  for (let i = 0; i < 100 && !onStep(id)(); i++) await new Promise((r) => setTimeout(r, 100));
  await new Promise((r) => setTimeout(r, 1200));
}
// setup(): answer the first-time chooser, unfilmed, when it is up
async function chooseCustom() {
  for (let i = 0; i < 30 && !document.querySelector(UI.modeCard("custom")); i++) await new Promise((r) => setTimeout(r, 100));
  const c = document.querySelector(UI.modeCard("custom"));
  if (c) { c.click(); await new Promise((r) => setTimeout(r, 1500)); }
}

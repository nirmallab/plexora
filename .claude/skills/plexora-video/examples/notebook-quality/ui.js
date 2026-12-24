// Shared by every app take of "Check quality" (stage_take.sh puts it in front of each take's storyboard):
// the targets in the notebook and in the QC review (scimapQc*.js), the HUD, the camera of the review's tissue
// map, and small helpers. A target is a selector, or a function returning an element or a page point [x, y].

// the first VISIBLE element matching a selector, optionally holding some text
const vis = (sel, text) => () => [...document.querySelectorAll(sel)]
  .find((e) => e.offsetParent !== null && e.getBoundingClientRect().width > 0
    && (!text || (text instanceof RegExp ? text.test(e.textContent.trim()) : e.textContent.trim().includes(text))));
const row = (label) => () => [...document.querySelectorAll(".sm-qr-card-check")].find((r) => r.offsetParent && r.textContent.trim().startsWith(label));

const UI = {
  // ---- the notebook
  tool: '[data-guide="tool:quality"]',
  cell: () => [...document.querySelectorAll(".sm-cell[data-cell]")].filter((c) => c.querySelector(".sm-cell-title")?.textContent.trim() === "Check quality").pop(),
  field: (k) => `[data-guide="field:${k}"]`,
  radius: '[data-guide="field:radius"] input',
  strict: '[data-guide="field:strict"] .sm-seg',
  run: vis(".sm-cell[data-cell] button", /^Check quality$/),
  review: ".sm-qr-card-go",
  count: ".sm-qr-card-count",
  // ---- the review
  main: ".sm-qr-main",
  steps: "ol.sm-qr-stepper",
  dot: (name) => `.sm-qr-step-dot[aria-label^="${name}"]`,
  step: (name) => () => [...document.querySelectorAll("ol.sm-qr-stepper button[aria-label^='Step']")].find((b) => b.textContent.includes(name)),
  card: "[data-sec=decide]",
  exclude: ".sm-qr-choice.is-exclude",
  keep: ".sm-qr-choice.is-keep",
  next: vis(".sm-qr-dc-next"),
  suggest: ".sm-qr-suggest",
  impact: ".sm-qr-impact",
  fewer: "button[aria-label='One cycle fewer']",
  more: "button[aria-label='One cycle more']",
  outImages: vis(".sm-qr-cyc-under button", /^Exclude/),
  clear: vis(".sm-qr-cyc-links button", /^Clear/),
  tiles: ".sm-qr-cyc-tiles",
  tile: (label) => () => [...document.querySelectorAll(".sm-qr-tile")].find((t) => t.offsetParent && t.textContent.startsWith(label)),
  chart: ".sm-qr-dist",
  knob: ".sm-qr-move-hit",
  putBack: vis(".sm-qr-pending-reset"),
  map: ".sm-qr-map",
  stage: ".sm-qv-stage",
  cells: () => [...document.querySelectorAll(".sm-qr-finding summary")].find((s) => s.textContent.includes("Look at the cells")),
  refine: () => [...document.querySelectorAll(".sm-qr-finding summary")].find((s) => s.textContent.includes("Refine")),
  how: (t) => vis(".sm-qr-how button", t),
  tilesGrid: ".sm-qr-tiles-grid",
  image: (n) => () => [...document.querySelectorAll(".sm-qr-image")].find((r) => r.textContent.includes(n)),
  apply: vis(".sm-qr-main button", /^Apply decisions$/),
  section: (text) => () => [...document.querySelectorAll(".sm-qr-main *")].find((e) => e.offsetParent && e.textContent.trim().startsWith(text) && e.children.length < 3 && e.getBoundingClientRect().height < 60),
};

// the HUD: "Check quality · <chapter> · k of 7", bottom left (the notebook keeps its top-right corner busy)
const CH = ["", "Settings", "Read the results", "Cells and cycles", "Cell size", "Folds and artifacts", "Position and edges", "Apply"];
function hud(k, duration, from = 0.4, off) {
  return { label: "Check quality", from: from - 0.5, to: duration + 5, total: 7, at: "bottom-left",
           chapters: [[from, CH[k]]], progress: () => k, ...(off ? { off } : {}) };
}

const ease = (e) => (e < 0.5 ? 4 * e * e * e : 1 - Math.pow(-2 * e + 2, 3) / 2);
// scroll an element as a pure function of time: keys [[t, y]], eased between them; y may be a function
// returning a scrollTop (read once, at its key)
function scrollEl(sel, keys, dur = 0.9) {
  const memo = new Map();
  const at = (i) => { const y = keys[i][1]; if (typeof y !== "function") return y; if (!memo.has(i)) memo.set(i, y()); return memo.get(i); };
  return (s) => {
    const el = document.querySelector(sel);
    if (!el || s < keys[0][0]) return;
    let y = at(0);
    for (let i = 1; i < keys.length; i++) {
      if (s <= keys[i][0]) break;
      const from = y, to = at(i);
      y = from + (to - from) * ease(Math.min(1, (s - keys[i][0]) / dur));
    }
    if (Math.abs(el.scrollTop - y) > 0.4) el.scrollTop = y;
  };
}
// the review's scrollTop that puts an element `top` px below the top of the window
const scrollTo = (target, top = 300) => () => {
  const m = document.querySelector(UI.main), e = typeof target === "function" ? target() : document.querySelector(target);
  return e && m ? Math.max(0, Math.min(m.scrollHeight - m.clientHeight, m.scrollTop + e.getBoundingClientRect().top - top)) : (m ? m.scrollTop : 0);
};

// The review's tissue map over Sample_5's image, flown as a pure function of time: keys [[t, [x, y, visible width]]]
// in full-resolution image px; null = the whole image. grabMap() (in setup, before the review opens) keeps the
// map's image layer, so the camera moves the layer's own way: the cells and outlines follow it.
const IMG = 45381;                                    // Sample_5's width, px
function grabMap() {
  const make = window.ScimapTissue.create;
  window.ScimapTissue.create = (o) => (window.__tissue = make(o));
}
function mapCam(keys) {
  let last = "";
  return (s) => {
    const T = window.__tissue;
    if (!T || !T.view() || s < keys[0][0]) return;
    let i = 0;
    while (i < keys.length - 1 && s >= keys[i + 1][0]) i++;
    const a = keys[i][1], b = i < keys.length - 1 ? keys[i + 1][1] : a;
    const e = i < keys.length - 1 ? ease((s - keys[i][0]) / (keys[i + 1][0] - keys[i][0])) : 1;
    const bump = (keys[i + 1] || [])[2] || 0;         // lift the camera on a long flight
    const w = Math.exp(Math.log(a[2]) + (Math.log(b[2]) - Math.log(a[2])) * e + bump * Math.sin(Math.PI * e));
    // when the zoom changes, travel with the wider of the two views, so the target stays in frame
    const r = Math.abs(Math.log(b[2] / a[2])) > 0.2 && !bump ? (w - a[2]) / (b[2] - a[2]) : e;
    const v = [a[0] + (b[0] - a[0]) * r, a[1] + (b[1] - a[1]) * r, w];
    const key = v.map((n) => n.toFixed(2)).join();
    if (key === last) return;
    last = key;
    T.setView({ x: v[0] / IMG, y: v[1] / IMG, zoom: IMG / v[2] });
  };
}

// setup(): open the review at a finding, unfilmed, with its image, the map's channels and layers as the shot wants
// them (the review keeps these per tab; written before it opens, they are what it comes back to)
async function openReview(fid, { image = null, channels = null, layers = {}, folds = {} } = {}) {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  for (let i = 0; i < 100 && !document.querySelector(UI.review); i++) await wait(100);
  grabMap();
  const nb = location.pathname.split("/").pop(), cell = document.querySelector(UI.review).closest("[data-cell]").dataset.cell;
  const f = { ...folds };
  if (channels) f["map:layer:channels"] = channels;
  for (const [k, v] of Object.entries(layers)) f["map:layer:" + k] = v;
  sessionStorage.setItem("scimap.qcreview.last." + nb, JSON.stringify({ [cell]: { route: fid, images: image ? { [fid]: image } : {}, folds: f } }));
  document.querySelector(UI.review).click();
  for (let i = 0; i < 100 && !document.querySelector(".sm-qr-main .sm-qr-finding, .sm-qr-main .sm-qr-summary, .sm-qr-main article"); i++) await wait(100);
  await wait(2500);
}
const go = (fid) => window.ScimapQc.current().go(fid);

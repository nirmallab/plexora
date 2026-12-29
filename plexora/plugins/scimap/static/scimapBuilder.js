// SCIMAP notebook: the Cell Type Builder.
//
// The Cell types step's own body (Match markers, then Automatic or Custom) and the builder that opens over the
// notebook on the shared sheet (scimapSheet.js): a top-down tree or an outline of the cell types, one composer
// to write them in, the marker key, the templates (trees kept for any notebook), and the settings side panel. Ported from the design the owner
// approved (the Cell Type Builder prototype, v3); its CSS is scimapBuilder.css, every rule under .sm-ctb.
//
// ScimapBuilder.step(cell, ctx, values) -> the step's body (one node per step, kept between renders)
// ScimapBuilder.open(cell, ctx, origin)  -> opens the builder on that step, growing out of `origin`
//
// SCIMAP Pro does every reading: the knowledge base's tree comes from /celltypes/tree
// (hl.markerGraph.workflow), the check from /celltypes/check; the lexer here only colours and helps while typing.
window.ScimapBuilder = (function () {
"use strict";
let tipEl, STAGE, canvasSel;

/* ================= the notebook's data (setData, for each step) ================= */
let PANEL = [];            // the panel's markers (channel names), nuclear stains left out
let MATCH_ROWS = [];       // sm.ai.matchMarkers rows: {ch, st: matched|check|not_a_marker|unmatched, to, by, opts}
let ABSENT = {};           // channel -> its closest knowledge-base markers, while its match is unconfirmed
let UNUSED = {};           // channel -> why no cell type reads it
let READS = [];            // the channels Automatic reads, each needing a gate (phenostep.reads_of)
let KB_TEXT = "";          // the knowledge base's tree for this panel and context, each type written as a rule
let CONTEXT_ONLY = {};     // folded type name -> the contexts it exists in
let UNRESOLVABLE = {};     // folded type name -> which of its markers the panel lacks
let ALIAS = {};            // folded other names of a marker -> the panel's channel
let STATE_SUGGEST = [];    // "Name: rule" states worth offering on this panel
let RELATIONS = [];        // [text, source] relations the knowledge base proposes (Advanced)
let GATE_STEP = false;    // the notebook's Gate step has run (its Done saved GMM gates): the ungated note says so
let GATES = {};           // {channel: {gated: [project], missing: [project], low, by, status}} (gates.marker_status)
let KB_MARKERS = [];       // [canonical, [other names], class] for every knowledge-base marker (the marker search)
let GATED = null;          // the markers with a gate (the step's cell.gated); null: not known
let KB_TREE = [], KB = {};
let PAPERS = {};           // folded type or state name -> the papers its markers were read from: {n, top: [[title, year, link]]}
let KB_STATES = [];        // the knowledge base's states this panel measures: {name, rule, on: [type names]} (phenostep.kb_states)
const NAME_ALIAS = { dc: "dendritic cells", dcs: "dendritic cells", mac: "macrophage", "cd8 t": "cd8 t cell", "cd4 t": "cd4 t cell", tc: "t cell", "nk": "nk cell", "smc": "smooth muscle cell", "melanocyte": "melanocytic cell" };
const TISSUES = { common: ["Skin", "Lymph node", "Tonsil"], all: ["Skin", "Lymph node", "Tonsil", "Lung", "Colon", "Breast", "Liver", "Kidney", "Pancreas", "Prostate", "Spleen", "Bone marrow", "Brain", "Ovary"] };
const DISEASES = { Skin: ["Melanoma", "Basal cell carcinoma", "Squamous cell carcinoma", "Psoriasis", "Atopic dermatitis"],
  "Lymph node": ["Lymphoma", "Metastatic melanoma", "Reactive lymphadenitis"], Tonsil: ["Tonsillitis", "Squamous cell carcinoma"],
  other: ["Melanoma", "Lung adenocarcinoma", "Colorectal cancer", "Breast cancer", "Hepatocellular carcinoma", "Glioblastoma", "Crohn disease", "Ulcerative colitis"] };
/* the species the tissue is from (biocognia_markers.graph.SPECIES): a mouse panel reads the knowledge base's mouse
   variants of states (GL7 on germinal-centre B cells and Tfh); not set reads the general states, as for human */
const SPECIES = ["Human", "Mouse"];
const speciesName = (v) => { const s = String(v || "").trim().toLowerCase(); return SPECIES.find((x) => x.toLowerCase() === s) || null; };
const STATE_IDEAS = [["Proliferating", ["KI67", "Ki67", "MKI67", "PCNA"]], ["Exhausted", ["PD1", "PD-1", "TIM3", "LAG3"]], ["Cytotoxic", ["GZMB", "Granzyme B"]], ["PD-L1 high", ["PDL1", "PD-L1"]]];
/* marker ideas for names the knowledge base does not hold; only markers on the panel are offered */
const NAME_HINTS = [[/exhaust/i, ["PD1+", "TIM3+", "LAG3+"]], [/prolif|cycling/i, ["Ki67+", "KI67+"]], [/tumou?r|melan|cancer/i, ["SOX10+", "MART1+", "CD45-"]],
  [/strom|fibro/i, ["SMA+", "CD45-", "CD31-"]], [/m2/i, ["CD163+"]], [/resident|trm/i, ["CD103+"]], [/stem|memory|tcf/i, ["TCF1+"]], [/cytotox|effector/i, ["GZMB+"]]];
const NUCLEAR = /^(dna|dapi|hoechst|nuclear)\d*$|^ir19[13]/i;

/** The notebook's data for one step: its panel, the knowledge base's tree, the marker matches. */
function setData(d) {
  PANEL = (d.panel || []).filter((m) => !NUCLEAR.test(m));
  MATCH_ROWS = d.match || [];
  ABSENT = Object.fromEntries(MATCH_ROWS.filter((r) => r.st === "check").map((r) => [r.ch, (r.opts || []).map((o) => o[0])]));
  UNUSED = Object.fromEntries(Object.keys(d.unused || {}).map((ch) => [ch, "No cell type reads it"]));
  READS = d.reads || [];
  KB_TEXT = d.kbText || "";
  CONTEXT_ONLY = d.contextOnly || {};
  UNRESOLVABLE = Object.fromEntries(Object.entries(d.unresolvable || {}).map(([n, why]) => [fold(n), why]));
  ALIAS = {};
  MATCH_ROWS.forEach((r) => { if (r.st === "matched" && r.to) ALIAS[String(r.to).toLowerCase()] = r.ch; });
  Object.assign(ALIAS, d.alias || {});
  const has = (m) => PANEL.find((p) => p.toLowerCase() === m.toLowerCase());
  STATE_SUGGEST = d.states || STATE_IDEAS.map(([n, ms]) => { const hit = [...new Set(ms.map(has).filter(Boolean))]; return hit.length ? `${n}: ${hit.slice(0, 2).map((m) => m + "+").join(", ")}` : null; }).filter(Boolean);
  RELATIONS = d.relations || [];
  KB_MARKERS = d.kbMarkers || KB_MARKERS;
  GATES = d.gates || {}; GATE_STEP = !!d.gate_step;
  KB_TREE = parseIndented(KB_TEXT);
  KB_STATES = d.kbStates || [];
  PAPERS = Object.fromEntries(Object.entries(d.papers || {}).map(([n, v]) => [fold(n), v]));
  KB = {};
  (function index(list, parent) { for (const n of list) { KB[fold(n.name)] = { name: n.name, rule: n.rule, parent, children: n.children.map((c) => c.name) }; index(n.children, n.name); } })(KB_TREE, null);
  KBCLS = null;
}

/* ================= helpers ================= */
// The builder's elements carry ids prefixed ctb-. The step's body may be drawn for more than one Cell types step,
// so its parts are found inside the step being drawn ($$), never by a document-wide id.
const $ = (id) => document.getElementById("ctb-" + id) || IDX[id] || null;
let STEP = null;   // the body of the step being drawn or edited
const $$ = (id) => (STEP ? STEP.querySelector("#ctb-" + id) : null);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fold = (s) => s.trim().toLowerCase().replace(/\s+/g, " ").split(" ").map((w) => w.length > 3 ? w.replace(/s$/, "") : w).join(" ");
let uidN = 0; const uid = () => "n" + (++uidN).toString(36);
let WS = null;    // the notebook (scimapWorkspace): its toast, its root
const toast = (t) => { if (WS && WS.toast) WS.toast(t); };
/* what floats (popovers, menus, the tooltip, the drag ghost) lives in one layer inside the notebook, so it takes
   the notebook's tokens and font, sits over the sheet, and goes when the notebook goes */
let layerEl = null;
function LAYER() {
  const root = (WS && WS.root) || document.querySelector("#sm_workspace") || document.body;
  if (!layerEl || !layerEl.isConnected || layerEl.parentNode !== root) {
    layerEl = document.createElement("div"); layerEl.className = "sm-ctb sm-ctb-layer"; root.appendChild(layerEl);
    if (tipEl) layerEl.appendChild(tipEl);
  }
  return layerEl;
}

/* ================= motion ================= */
/* CSS owns hover, focus and arrivals; these cover what CSS cannot reach: heights, FLIP moves, the d3 transitions.
   One easing everywhere (--ease, cubic-bezier(.2,0,0,1)) so the tree's nodes and edges land together. */
const RM = matchMedia("(prefers-reduced-motion: reduce)");
const EASE = "cubic-bezier(.2,0,0,1)", EASE_OUT = "cubic-bezier(.16,1,.3,1)", EASE_IN = "cubic-bezier(.4,0,1,1)";
function cubicBezier(x1, y1, x2, y2) {   // CSS's cubic-bezier() as a d3 ease
  const cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx, cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by;
  const X = (t) => ((ax * t + bx) * t + cx) * t, Y = (t) => ((ay * t + by) * t + cy) * t;
  return (x) => { let lo = 0, hi = 1, t = x; for (let i = 0; i < 22; i++) { const v = X(t); if (Math.abs(v - x) < 1e-5) break; if (v < x) lo = t; else hi = t; t = (lo + hi) / 2; } return Y(t); };
}
const easeStd = cubicBezier(.2, 0, 0, 1);
const dur = (ms) => (RM.matches ? 0 : ms);
function anim(el, kf, o) { if (RM.matches || !el || !el.animate) return null; return el.animate(kf, { duration: 200, easing: EASE, ...o }); }
/* what must happen after an animation never waits on its finish event alone (a background tab may hold it): a timer backs it up */
function after(a, ms, fn) { let done = false; const go = () => { if (!done) { done = true; fn(); } }; if (!a) { go(); return; } a.onfinish = go; setTimeout(go, ms + 40); }
/* open and close a block by its height (the Match markers panel) */
function revealH(el, ms = 260) {
  if (!el) return; const h = el.offsetHeight, ov = el.style.overflow; el.style.overflow = "hidden";
  const a = anim(el, [{ height: "0px", opacity: 0 }, { height: h + "px", opacity: 1 }], { duration: ms, easing: EASE_OUT });
  const end = () => { el.style.overflow = ov; }; if (a) a.onfinish = a.oncancel = end; else end();
}
function concealH(el, done, ms = 180) {
  if (!el) { done(); return; } const h = el.offsetHeight; el.style.overflow = "hidden";
  const a = anim(el, [{ height: h + "px", opacity: 1 }, { height: "0px", opacity: 0 }], { duration: ms, easing: EASE_IN, fill: "forwards" });
  after(a, ms, done);
}
/* a pointer drag ends in a click on whatever lies under it; swallow that one click */
function suppressClick() { const k = (e) => { e.stopPropagation(); e.preventDefault(); }; document.addEventListener("click", k, true); setTimeout(() => document.removeEventListener("click", k, true), 0); }

/* knowledge base as a tree */
function parseIndented(text) {
  const roots = [], stack = [];
  for (const raw of text.split("\n")) {
    if (!raw.trim() || raw.trim().startsWith("@")) continue;
    const depth = Math.floor(raw.match(/^ */)[0].length / 4), line = raw.trim();
    const i = line.indexOf(":");
    const n = { name: (i < 0 ? line : line.slice(0, i)).trim(), rule: i < 0 ? null : line.slice(i + 1).trim() || null, children: [] };
    while (stack.length > depth) stack.pop();
    (stack.length ? stack[stack.length - 1].children : roots).push(n);
    stack.push(n);
  }
  return roots;
}
function kbFor(name) {
  let f = fold(name); if (NAME_ALIAS[f]) f = fold(NAME_ALIAS[f]);
  const k = KB[f]; if (!k) return null;
  const only = CONTEXT_ONLY[f]; if (only && !only.some((c) => ctxWords().includes(c))) return null;
  // a type whose marker was left unmatched cannot be called
  if (k.rule && lex(k.rule).some((t) => t.k === "m" && t.role === "pos" && t.r.ok && ABSENT[t.r.channel] && S.match[t.r.channel] !== ABSENT[t.r.channel][0])) return null;
  return k;
}
function unresolvable(name) { let f = fold(name); if (NAME_ALIAS[f]) f = fold(NAME_ALIAS[f]); return UNRESOLVABLE[f] || null; }
function ctxWords() { return [S.tissue, S.disease].filter(Boolean).map((s) => s.toLowerCase()); }

/* ================= rule lexer (provisional; the server's parse_rule is the authority) ================= */
function resolveMarker(name) {
  const n = name.replace(/^"|"$/g, "");
  const hit = PANEL.find((p) => p.toLowerCase() === n.toLowerCase());
  if (hit) return { ok: true, channel: hit };
  const a = ALIAS[n.toLowerCase()]; if (a) return { ok: true, channel: a, alias: true };
  const near = PANEL.filter((p) => p.toLowerCase().startsWith(n.toLowerCase().slice(0, 3))).slice(0, 2);
  return { ok: false, near };
}
function lex(text) {
  const out = []; const re = /\s*(\(|\)|,|;|\bor\b|\band\b|"[^"]*"\S*|[^\s,;()]+)/gi; let m;
  while ((m = re.exec(text || ""))) {
    const t = m[1];
    if (t === "(" || t === ")" || t === "," || t === ";") out.push({ k: t });
    else if (/^or$/i.test(t)) out.push({ k: "or" });
    else if (/^and$/i.test(t)) out.push({ k: "," });
    else {
      const mm = t.match(/^(.*?)(\+\/-|±|-\?|\+|-|\?)?$/);
      const role = { "+": "pos", "-": "neg", "±": "eit", "+/-": "eit", "?": "ifm", "-?": "ifm" }[mm[2] || ""] || null;
      out.push({ k: "m", name: mm[1], role, glyph: mm[2] === "+/-" ? "±" : mm[2] === "-?" ? "?" : (mm[2] || ""), r: resolveMarker(mm[1]) });
    }
  }
  return out;
}
/* `state`: a state's rule (`Cycling: Ki67+ on T cell`), which a positive marker always names. A cell type's rule may
   be negatives only (`Ly6G−`): a bin, where cells go that meet it and nothing more specific names (SCIMAP Pro's
   engine, biocognia-markers 0.2.10) -- with at least one negative always checked (not `?`). */
function checkRule(text, opts) {
  const state = Boolean(opts && opts.state);
  const toks = lex(text), probs = []; if (!toks.length) return { toks, probs };
  let depth = 0; const levels = [{ or: false, comma: false }];
  for (const t of toks) {
    if (t.k === "(") { depth++; levels.push({ or: false, comma: false }); }
    else if (t.k === ")") { depth--; levels.pop(); if (depth < 0) { probs.push("Unmatched )"); depth = 0; levels.push({}); } }
    else if (t.k === "or") levels[levels.length - 1].or = true;
    else if (t.k === ",") levels[levels.length - 1].comma = true;
    else if (t.k === ";") levels[levels.length - 1] = { or: false, comma: false };
    else if (t.k === "m") {
      if (!t.role) probs.push(`${t.name} needs + or −`);
      if (!t.r.ok) probs.push(t.r.near && t.r.near.length ? `${t.name} is not in the panel. ${t.r.near.join(" or ")}?` : `${t.name} is not in the panel`);
    }
    const L = levels[levels.length - 1]; if (L && L.or && L.comma && !L.flag) { L.flag = true; probs.push("Brackets needed: (A+ or B+), C−"); }
  }
  if (depth > 0) probs.push("Unclosed (");
  const ms = toks.filter((t) => t.k === "m");
  // a cell type may be negative markers only (a bin); a state needs a positive marker
  if (state && ms.length && !ms.some((t) => t.role === "pos")) probs.push("Needs one positive marker");
  // `or` joins positives and negatives (`CD3+ or Ly6G−`: two alternatives); ± allows a marker, so it is no alternative
  toks.forEach((t, i) => { if (t.k === "or") [toks[i - 1], toks[i + 1]].forEach((x) => { if (x && x.k === "m" && x.role === "eit") probs.push("“or” cannot join a ± marker"); }); });
  return { toks, probs: [...new Set(probs)] };
}
function tokensHTML(text) {
  const toks = lex(text); let h = ""; let open = 0;
  for (const t of toks) {
    if (t.k === "(") { h += '<span class="tk-grp">'; open++; }
    else if (t.k === ")") { if (open) { h += "</span>"; open--; } }
    else if (t.k === "or") h += '<span class="tk-or">or</span>';
    else if (t.k === ";") h += '<span class="tk-semi">;</span>';
    else if (t.k === "m") {
      const cls = !t.r.ok || !t.role ? "bad" : t.role;
      const tip = !t.r.ok ? "Not in the panel" : t.r.alias ? `${t.r.channel} in this panel` : { pos: "positive", neg: "negative", eit: "either", ifm: "if measured" }[t.role] || "needs + or −";
      h += `<span class="tk ${cls}" title="${esc(tip)}">${esc(t.name)}<span class="rr">${esc(t.glyph === "-" ? "−" : t.glyph)}</span></span>`;
    }
  }
  return h + "</span>".repeat(open);
}
/* the composer's mirror: exactly the characters in the field (never one more or less, or the caret drifts), coloured
   by what they are. A token is only marked wrong once it is finished: signed, or followed by something. */
function hlRule(text, base, flash) {
  let h = "", last = 0, m; const re = /(\s+)|([(),;])|("[^"]*"\S*|[^\s,;()]+)/g;
  const fl = (a, b) => (flash && a < flash[1] && b > flash[0] ? " flash" : "");
  while ((m = re.exec(text))) {
    if (m.index > last) h += esc(text.slice(last, m.index));
    const w = m[0], a = base + m.index, b = a + w.length; last = m.index + w.length;
    if (m[1]) h += w;
    else if (m[2]) h += `<span class="h-p${fl(a, b)}">${esc(w)}</span>`;
    else if (/^(or|and)$/i.test(w)) h += `<span class="h-k${fl(a, b)}">${esc(w)}</span>`;
    else {
      const mm = w.match(/^(.*?)(\+\/-|±|-\?|\+|-|\?)?$/), sign = mm[2] || "";
      const role = { "+": "pos", "-": "neg", "±": "eit", "+/-": "eit", "?": "ifm", "-?": "ifm" }[sign] || "";
      const done = !!sign || last < text.length, r = resolveMarker(mm[1]);
      const bad = done && (!r.ok || !sign) ? " h-bad" : "";
      h += `<span class="h-m ${role}${bad}${fl(a, b)}">${esc(mm[1])}</span>${sign ? `<span class="h-s ${role}${bad}${fl(a, b)}">${esc(sign)}</span>` : ""}`;
    }
  }
  return h + esc(text.slice(last));
}
function hlLine(line, mode, base, flash) {
  if (mode === "markers") return hlRule(line, base, flash);
  if (mode === "name" || mode === "confirmDelete") return esc(line);
  if (mode === "state") return hlState(line, base, flash);
  const i = line.indexOf(":");
  if (i < 0) return looksLikeRule(line) && mode !== "edit" ? hlRule(line, base, flash) : esc(line);
  return esc(line.slice(0, i)) + '<span class="h-c">:</span>' + hlRule(line.slice(i + 1), base + i + 1, flash);
}
/* a state's line: Name, its markers, then "on" and the cell types it sits on. Nothing after "on" yet: a highlighted
   slot where the caret is, so it is plain where the cell types go. */
function hlState(line, base, flash) {
  const st = splitState(line);
  if (st.colon < 0) return esc(line);
  const head = esc(line.slice(0, st.colon)) + '<span class="h-c">:</span>';
  if (st.onAt < 0) return head + hlRule(line.slice(st.colon + 1), base + st.colon + 1, flash);
  const kw = line.slice(st.ruleEnd, st.onAt), m = kw.match(/^(\s*)(on)(\s*)$/i);
  const after = line.slice(st.onAt), names = allTypeNames().map(fold);
  const types = after.split(/(,)/).map((p) => { if (p === ",") return '<span class="h-p">,</span>';
    const mm = p.match(/^(\s*)(.*?)(\s*)$/); return mm[1] + (mm[2] && names.includes(fold(mm[2])) ? `<span class="h-t">${esc(mm[2])}</span>` : esc(mm[2])) + mm[3]; }).join("");
  return head + hlRule(line.slice(st.colon + 1, st.ruleEnd), base + st.colon + 1, flash) + esc(m[1]) + '<span class="h-k">on</span>' + esc(m[3]) + types
    + (after.trim() ? "" : `<span class="h-slot${m[3] ? "" : " gap"}">cell type</span>`);
}
/* fit a rule to its box: whole tokens while they fit, then "+N". Never a token cut in half or faded out, since the token
   at the end is as likely as any to be the one that matters (a negative often comes last). Idempotent: it can re-run
   when the fonts arrive or the box changes width. */
function fitRule(rl) {
  if (!rl) return;
  rl.querySelectorAll(":scope > .tk-more").forEach((x) => x.remove());
  const kids = [...rl.children].filter((k) => !k.classList.contains("stags")); kids.forEach((k) => { k.hidden = false; });
  const W = rl.clientWidth; if (!W || rl.scrollWidth <= W + 1) return;
  const tags = rl.querySelector(":scope > .stags"), room = W - 32 - (tags ? tags.offsetWidth + 4 : 0), x0 = rl.offsetLeft;
  let cut = kids.findIndex((k) => k.offsetLeft - x0 + k.offsetWidth > room); if (cut < 0) return;
  while (cut > 0 && /\btk-(or|semi)\b/.test(kids[cut - 1].className)) cut--;   // never end on "or" or ";"
  const gone = kids.slice(cut), toks = gone.flatMap((k) => (k.matches(".tk") ? [k] : [...k.querySelectorAll(".tk")]));
  if (!toks.length) return;
  gone.forEach((k) => { k.hidden = true; });
  const more = document.createElement("span"); more.className = "tk-more" + (toks.some((t) => t.classList.contains("neg")) ? " neg" : "");
  more.textContent = "+" + toks.length; more.dataset.tip = gone.map((k) => k.textContent).join(" ").replace(/\s+/g, " ").trim();
  if (tags) rl.insertBefore(more, tags); else rl.appendChild(more);
}
const fitRules = (root) => (root || document).querySelectorAll(".node .rl, .olr .rl").forEach(fitRule);
function renderHL() {
  const t = $("cIn"), v = t.value; let h = "", off = 0;
  v.split("\n").forEach((line, i) => { if (i) { h += "\n"; off++; } h += hlLine(line, C.mode, off, C.flash); off += line.length; });
  $("cHl").innerHTML = h + (v.endsWith("\n") ? " " : "");   // a trailing newline needs a character to hold its line
  $("cHl").scrollTop = t.scrollTop; C.flash = null;
}
/* a rule read aloud, in the Key's words: "has CD68 or CD163, and lacks CD3e" */
function readRule(text) {
  const toks = lex(text); let i = 0;
  const nm = (t) => `<b>${esc(t.name.replace(/^"|"$/g, ""))}</b>`;
  const list = (ms) => (ms.length <= 1 ? ms.join("") : ms.slice(0, -1).join(", ") + " and " + ms[ms.length - 1]);
  function unit() {
    const t = toks[i++]; if (!t) return { kind: "x", text: "" };
    if (t.k === "(") { const ps = alt(); if (toks[i] && toks[i].k === ")") i++; return { kind: "grp", text: join(ps) }; }
    if (t.k !== "m") return { kind: "x", text: "" };
    const m = nm(t);
    return { pos: { kind: "has", m, text: "has " + m }, neg: { kind: "lacks", m, text: "lacks " + m },
      eit: { kind: "eit", m, text: m + " not needed" }, ifm: { kind: "ifm", m, text: "lacks " + m + " where measured" } }[t.role] || { kind: "x", text: "" };
  }
  function clause() {
    const us = [unit()]; while (toks[i] && toks[i].k === "or") { i++; us.push(unit()); }
    if (us.length === 1) return us[0];
    if (us.some((u) => u.kind === "grp")) return { kind: "or", text: "either " + us.map((u) => u.text).join(", or ") };
    return { kind: "or", text: us.every((u) => u.kind === "has") ? "has " + us.map((u) => u.m).join(" or ") : us.map((u) => u.text).join(" or ") };
  }
  function alt() { const ps = []; while (i < toks.length && toks[i].k !== ";" && toks[i].k !== ")") { if (toks[i].k === ",") { i++; continue; } ps.push(clause()); } return ps; }
  function join(ps) {   // neighboring "has" (or "lacks") merge: "has CD3e and CD8a, and lacks CD4"
    const out = [];
    for (const p of ps) { const l = out[out.length - 1]; if (l && (p.kind === "has" || p.kind === "lacks") && l.kind === p.kind) l.ms.push(p.m); else out.push({ ...p, ms: p.m ? [p.m] : [] }); }
    const tx = out.map((p) => (p.kind === "has" || p.kind === "lacks" ? `${p.kind} ${list(p.ms)}` : p.text)).filter(Boolean);
    return tx.length <= 1 ? tx.join("") : tx.slice(0, -1).join(", ") + ", and " + tx[tx.length - 1];
  }
  // ";" ends a clause and the next one must hold too: AND, read after "or" (SCIMAP Pro's grammar)
  const parts = []; while (i < toks.length) { parts.push(join(alt())); if (toks[i]) i++; }
  const said = parts.filter(Boolean);
  return said.length <= 1 ? said.join("") : said.slice(0, -1).join(", ") + ", and " + said[said.length - 1];
}

/* ================= state: one per Cell types step ================= */
// The step's saved params hold what must survive (context, matches, route, the tree); the rest is the view.
function newState(p) {
  p = p || {};
  const saved = p.matches || {};
  return {
    tissue: p.tissue || null, disease: p.disease || null, species: speciesName(p.species),
    match: Object.fromEntries(MATCH_ROWS.map((r) => [r.ch, saved[r.ch] !== undefined ? (saved[r.ch] || "")
      : r.st === "matched" ? r.to : r.st === "check" ? r.opts[0][0] : r.st === "unmatched" ? "" : "not"])),
    matchOk: !!p.matches_ok || !MATCH_ROWS.some(toCheck), matchOpen: !p.matches_ok && MATCH_ROWS.some(toCheck),
    matchMore: false, matchTouched: {},
    route: p.route === "auto" || p.route === "custom" ? p.route : null,
    // "gmm": the person chose GMM gates for the markers Automatic reads with no gate (tools.ungated_refusal)
    ungated: p.ungated === "gmm" ? "gmm" : null,
    model: modelFrom(p),
    sel: null, view: "tree", collapsed: new Set(),
    settings: { mode: { conservative: "Careful", balanced: "Balanced", exploratory: "Exploratory" }[p.mode] || "Balanced", kbStates: p.kb_states !== false, kb: p.kb !== false,
      unknown: typeof p.unknown === "string" ? p.unknown : "Unknown", conflict: typeof p.conflict === "string" ? p.conflict : "Conflict",
      likely: typeof p.likely === "string" ? p.likely : " (likely)", borderline: !!p.uncertainty, ghosts: true },
    undo: [], redo: [],
  };
}
let S = { model: { types: [], states: [] }, match: {}, settings: {}, collapsed: new Set(), undo: [], redo: [] };
/* a channel the person must look at: SCIMAP Pro found close markers (check) or none (unmatched) */
const toCheck = (r) => r.st === "check" || r.st === "unmatched";

/* The step stores rows (phenostep: {parent, name, pos, any, neg, may, ifm, kb}, and `rule`, the text as written).
   A row from before the builder has only its chip groups; they are written back as rule text here. */
function partsRule(r) {
  const q = (m) => ((r.ifm || []).includes(m) ? "?" : "");
  const bits = [];
  (r.pos || []).forEach((m) => bits.push(m + "+" + q(m)));
  const many = (r.pos || []).length + (r.neg || []).length + (r.any || []).length > 1;
  (r.any || []).forEach((g) => { const t = g.map((m) => m + "+" + q(m)).join(" or "); bits.push(g.length > 1 && many ? "(" + t + ")" : t); });
  (r.neg || []).forEach((m) => bits.push(m + "-" + q(m)));
  (r.may || []).forEach((m) => bits.push(m + "±"));
  return bits.join(", ") || null;
}
function modelFrom(p) {
  const types = [], byName = {};
  (p.rules || []).forEach((r) => {
    if (!r || !r.name) return;
    const n = { uid: uid(), name: r.name, rule: r.rule || (r.kb ? null : partsRule(r)), children: [] };
    byName[r.name] = n;
    (r.parent && r.parent !== "all" && byName[r.parent] ? byName[r.parent].children : types).push(n);
  });
  const states = (p.states || []).filter((s) => s && s.name).map((s) => ({ name: s.name,
    rule: s.rule || [...(s.pos || []).map((m) => m + "+"), ...(s.neg || []).map((m) => m + "-")].join(", "), on: (s.on || []).slice() }));
  return { types, states };
}
/** The tree as the step's rows, parents first; a type with no rule of its own is the knowledge base's. */
function rowsFrom(model) {
  const rows = [];
  walk(model.types, (n, p) => rows.push({ parent: p ? p.name : "all", name: n.name, rule: n.rule || null, kb: !n.rule }));
  return { rules: rows, states: model.states.map((s) => ({ name: s.name, rule: s.rule, on: s.on.slice() })) };
}
function snapshot() { return JSON.stringify({ m: S.model, sel: S.sel }); }
/* every edit to the tree a person makes passes here once, before it is made */
function commit() { S.undo.push(snapshot()); if (S.undo.length > 200) S.undo.shift(); S.redo = []; window.PlexoraTelemetry?.use("notebook.workflow.edit"); told("define"); }
/* where the person is in phenotyping, for the usage counts (server/usage.py) */
function told(at) { if (WS && window.ScimapApi) window.ScimapApi.usage(WS.notebookId, "phenotype_" + at); }
function restore(s) { C.at = false; const o = JSON.parse(s); S.model = o.m; S.sel = o.sel; S.multi = new Set(); }
function undo() { if (!S.undo.length) return; window.PlexoraTelemetry?.friction("notebook.workflow.edit", "undo"); S.redo.push(snapshot()); restore(S.undo.pop()); C.mode = S.sel ? "edit" : "add"; C.target = S.sel; refresh(true); }
function redo() { if (!S.redo.length) return; S.undo.push(snapshot()); restore(S.redo.pop()); C.mode = S.sel ? "edit" : "add"; C.target = S.sel; refresh(true); }

/* model helpers */
function walk(list, fn, parent = null, depth = 0) { for (const n of list) { fn(n, parent, depth); walk(n.children, fn, n, depth + 1); } }
function find(u) { let hit = null; walk(S.model.types, (n, p) => { if (n.uid === u) hit = { n, p }; }); return hit; }
function siblingsOf(p) { return p ? p.children : S.model.types; }
function pathOf(u) { const out = []; let h = find(u); while (h) { out.unshift(h.n); h = h.p ? find(h.p.uid) : null; } return out; }
function count(list) { let c = 0; walk(list, () => c++); return c; }
// The knowledge base's types this panel can assign: a type with no markers here and no subtype that has some is left
// out (Fibroblast, Myoepithelial cell on a panel without their markers), never drawn as "no markers" (owner 2026-12-11).
function fromKB(list) {
  return list.filter((n) => kbFor(n.name)).map((n) => ({ uid: uid(), name: n.name, rule: null, children: fromKB(n.children) }))
    .filter((n) => kbFor(n.name).rule || n.children.length);
}
/* the states the graph draws: the knowledge base's (while Knowledge-base states is on) and, on the Custom route, the
   person's own; each under the types it sits on that the tree holds, so only states that can be assigned show */
function graphStates(own) {
  return [...(S.settings.kbStates !== false ? KB_STATES : []), ...(own ? S.model.states : [])]
    .filter((s) => s && s.name && s.rule).map((s) => ({ name: s.name, rule: s.rule, on: s.on || [] }));
}
function effRule(n) { if (n.rule) return n.rule; const k = kbFor(n.name); return k ? k.rule : null; }
function inherited(u) { return pathOf(u).slice(0, -1).map(effRule).filter(Boolean); }
function newNode(name, rule) { return { uid: uid(), name: name.trim(), rule: rule && rule.trim() ? rule.trim() : null, children: [] }; }
function addUnder(pu, node) { if (pu) { const h = find(pu); h.n.children.push(node); S.collapsed.delete(pu); } else S.model.types.push(node); }

/* problems for one node */
/* the panel's markers a rule names that have no gate yet: Run refuses them, so the builder says so first */
function ungated(rule) {
  if (!GATED || !rule) return [];
  return [...new Set(lex(rule).filter((t) => t.k === "m" && t.r && t.r.ok && !GATED.has(t.r.channel)).map((t) => t.r.channel))];
}
/* every marker the custom rules and states name with no gate: Run fits them by GMM once the person chooses it
   (S.ungated "gmm", the Automatic route's choice too; server: tools.py), else refuses them */
function customUngated() {
  const out = new Set();
  walk(S.model.types, (n) => ungated(n.rule).forEach((m) => out.add(m)));
  S.model.states.forEach((st) => ungated(st.rule).forEach((m) => out.add(m)));
  return [...out].sort();
}
function noGate(g) {
  return S.ungated === "gmm" ? { lvl: "warn", m: `No gate for ${g.join(", ")}: GMM fits one` }
    : { lvl: "bad", m: `No manual gate for ${g.join(", ")}. Use GMM gates, or set it in Gating` };
}
function problemsOf(n, p) {
  const out = [];
  if (n.rule) checkRule(n.rule).probs.forEach((m) => out.push({ lvl: "bad", m }));
  if (n.rule) { const g = ungated(n.rule); if (g.length) out.push(noGate(g)); }
  // SCIMAP Pro's own check of the whole workflow (checkWorkflow), where the builder found nothing wrong itself
  const said = CUR && CUR.check && CUR.check[n.uid];
  if (said && !out.some((x) => x.lvl === "bad")) said.forEach((x) => out.push(x));
  if (!n.rule && !kbFor(n.name)) {
    const u = unresolvable(n.name);
    if (u) out.push({ lvl: "warn", m: `${u}; write its markers` });
    else if (KB[fold(n.name)]) out.push({ lvl: "warn", m: `Not in the knowledge base for ${S.tissue || "this context"}${S.disease ? " · " + S.disease : ""}` });
    else if (!n.children.length) out.push({ lvl: "warn", m: "No markers" });
  }
  const sib = siblingsOf(p).filter((x) => fold(x.name) === fold(n.name));
  if (sib.length > 1) out.push({ lvl: "bad", m: "Same name twice here" });
  return out;
}
function allProblems() {
  const out = []; walk(S.model.types, (n, p) => problemsOf(n, p).forEach((x) => out.push({ ...x, uid: n.uid, name: n.name })));
  S.model.states.forEach((st, si) => { const g = ungated(st.rule); if (g.length) out.push({ ...noGate(g), uid: null, si, name: st.name }); });
  return out;
}

/* suggestions (stand-in for biocognia_markers.assist.suggest) */
function suggestChildren(pu) {
  const have = new Set(siblingsOf(pu ? find(pu).n : null).map((x) => fold(x.name)));
  let names;
  if (!pu) names = KB_TREE.map((n) => n.name);
  else { const k = kbFor(find(pu).n.name); names = k ? k.children : []; }
  return names.filter((x) => kbFor(x) && !have.has(fold(x)));
}
function suggestMarkers(n) {
  const out = []; const k = kbFor(n.name);
  if (k && k.rule) out.push(k.rule);
  for (const [re, ms] of NAME_HINTS) if (re.test(n.name)) out.push(ms.join(", "));
  const inh = new Set(inherited(n.uid).join(",").match(/[A-Za-z0-9]+(?=[+])/g) || []);
  return [...new Set(out)].filter((r) => !lex(r).every((t) => t.k !== "m" || inh.has(t.name))).slice(0, 4);
}
function namesFor(rule) {
  const pos = new Set(lex(rule).filter((t) => t.k === "m" && t.role === "pos" && t.r.ok).map((t) => t.r.channel));
  const scored = [];
  for (const f in KB) { const k = KB[f]; if (!kbFor(k.name)) continue;
    let chain = [], h = k; while (h) { if (h.rule) chain.push(...lex(h.rule).filter((t) => t.k === "m" && t.role === "pos").map((t) => t.r.channel)); h = h.parent ? KB[fold(h.parent)] : null; }
    const own = k.rule ? lex(k.rule).filter((t) => t.k === "m" && t.role === "pos").map((t) => t.r.channel) : [];
    if (own.length && own.some((c) => pos.has(c)) && chain.every((c) => pos.has(c) || !own.includes(c))) scored.push([own.filter((c) => pos.has(c)).length * 10 + chain.filter((c) => pos.has(c)).length, k.name]);
  }
  return scored.sort((a, b) => b[0] - a[0]).map((x) => x[1]).slice(0, 3);
}

/* ================= notebook step ================= */
const isMatched = (ch) => !!S.match[ch] && S.match[ch] !== "not";
function markerTotals() {
  const rows = MATCH_ROWS.filter((r) => r.st !== "not_a_marker");
  return { total: rows.length, matched: rows.filter((r) => isMatched(r.ch)).length,
    check: S.matchOk ? 0 : MATCH_ROWS.filter((r) => toCheck(r) && !S.matchTouched[r.ch]).length };
}
const CHECK = '<svg viewBox="0 0 12 12" width="11" height="11" fill="none" stroke="currentColor" stroke-width="1.8"><path d="m2.5 6.2 2.3 2.3 4.7-5"/></svg>';
/* context on top, then two numbered steps: 1 match markers, 2 choose how (open once step 1 is done) */
function strip() {
  const t = markerTotals(), done = S.matchOk;
  const title2 = { auto: "Automatic", custom: "Custom" }[S.route] || "Choose how";
  return `<div class="strip">
    <button class="pick" id="ctb-pT"><span class="k">Tissue</span><b>${esc(S.tissue || "—")}</b>${CHEV(true)}</button>
    <button class="pick" id="ctb-pD"><span class="k">Disease</span><b>${esc(S.disease || "None")}</b>${CHEV(true)}</button>
    <button class="pick" id="ctb-pS"><span class="k">Species</span><b>${esc(S.species || "Not set")}</b>${CHEV(true)}</button></div>
  <section class="stp${done ? " done" : " cur"}"><button class="sh" id="ctb-s1h" aria-expanded="${S.matchOpen}"><span class="sn">${done ? CHECK : "1"}</span><b>Match markers</b>
    <span class="sstat">${t.check ? `<span class="dot"></span>${t.check} to check · ` : ""}${t.matched} of ${t.total} matched</span>${CHEV(!S.matchOpen)}</button>${S.matchOpen ? matchPanel() : ""}</section>
  <section class="stp two${done ? " cur" : " wait"}"><div class="sh"><span class="sn">2</span><b>${title2}</b>${done ? "" : '<span class="sstat">after step 1</span>'}</div>`;
}
/* Match markers (mock-up M5): closest match pre-filled, ambiguous first, confirmed with one button */
function matchPanel() {
  const row = (r) => {
    const v = S.match[r.ch] || "", fresh = !S.matchOk && !S.matchTouched[r.ch];
    let opts = [], cls = "", note = "";
    if (r.st === "check") { opts = r.opts.map((o) => o[0]); if (fresh && v === r.opts[0][0]) { cls = r.opts.length > 1 ? "amb" : "sug"; note = r.opts.length > 1 ? `${r.opts.length} close: ${opts.join(", ")}` : "closest"; } }
    else if (r.st === "matched") { opts = [r.to]; note = r.by + (UNUSED[r.ch] ? " · no cell type uses it" : ""); }
    else note = r.why + (r.ex ? " · example row" : "");
    return `<tr${r.st === "matched" ? ' class="named"' : ""}><td class="ch">${esc(r.ch)}</td><td><button class="msel ${cls}${v === "not" || !v ? " no" : ""}" data-ch="${esc(r.ch)}" aria-label="Marker for ${esc(r.ch)}">
      ${cls ? '<i class="mdot"></i>' : ""}<span>${esc(v === "not" ? "Not a marker" : v || "No match")}</span><svg viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.4"><path d="m2 4 3 3 3-3"/></svg></button></td>
      <td class="nt">${esc(note)}</td></tr>`;
  };
  const checks = MATCH_ROWS.filter(toCheck).sort((a, b) => (b.opts || []).length - (a.opts || []).length);
  const nots = MATCH_ROWS.filter((r) => r.st === "not_a_marker"), named = MATCH_ROWS.filter((r) => r.st === "matched");
  return `<div class="mp"><table class="mt"><tbody>${checks.map(row).join("")}${nots.map(row).join("")}${S.matchMore ? named.map(row).join("") : ""}</tbody></table>
    <div class="mp-foot"><button class="lnk" id="ctb-mpMore">${S.matchMore ? "Hide name matches" : `${named.length} matched by name`}${CHEV(!S.matchMore)}</button><span class="sp"></span>
    ${S.matchOk ? "" : '<span class="mlegend"><i style="background:var(--accent)"></i><span>closest</span><i class="sw2" style="background:var(--warn-dot)"></i><span>ambiguous</span></span>'}<button class="btn primary" id="ctb-mpOk">${S.matchOk ? "Done" : "Use these matches"}</button></div></div>`;
}
function callText() {
  const mk = MATCH_ROWS.filter((r) => r.st !== "matched" || S.match[r.ch] !== r.to).map((r) => `"${r.ch}": ${isMatched(r.ch) ? `"${S.match[r.ch]}"` : "None"}`).join(", ");
  const args = [`workflow=text`, S.tissue ? `tissue="${S.tissue.toLowerCase()}"` : null, S.disease ? `disease="${S.disease.toLowerCase()}"` : null,
    S.species ? `species="${S.species.toLowerCase()}"` : null, mk ? `markers={${mk}}` : null, `mode="${{ Careful: "conservative", Balanced: "balanced", Exploratory: "exploratory" }[S.settings.mode]}"`,
    S.settings.kbStates ? null : "states=False", S.settings.borderline ? "uncertainty={}" : null].filter(Boolean);
  return `sm.tl.autoPhenotype(adata,\n    ${args.join(",\n    ")})`;
}
const GO_ICON = '<svg class="go" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3 8h10M9 4l4 4-4 4"/></svg>';
function renderStep() {
  const L = CUR, b = STEP; if (!L || !b) return;
  // every handler first makes its own step the current one: a notebook can hold more than one Cell types step
  const bind = (id, fn) => { const el = $$(id); if (el) el.onclick = (e) => { use(L); fn(e); }; };
  if (L.error) {
    // the notebook's own notice (role alert, the server's title); dismissing it reads again
    const retry = () => { L.error = null; L.data = null; L.loading = false; L.ctx.rerender(L.cell.id); };   // step() reads again
    if (WS && WS.noticeNode) { b.innerHTML = ""; b.append(WS.noticeNode(L.error, retry)); }
    else b.innerHTML = `<p class="ctb-note bad">${esc(L.error.message || L.error)}</p>`;
    return;
  }
  if (!L.data) { b.innerHTML = '<p class="ctb-note"><span class="sm-spin"></span>Reading the knowledge base for this panel…</p>'; return; }
  const nAuto = Object.keys(KB).filter((f) => kbFor(KB[f].name) && KB[f].rule).length;
  const routeChanged = L.lastRoute !== S.route; L.lastRoute = S.route;
  if (!S.route) {
    b.innerHTML = strip() + `<div class="cards">
      <button class="route" id="ctb-rAuto">${GO_ICON}<h3>Automatic</h3><p>${nAuto} cell type${nAuto === 1 ? "" : "s"} this panel can call</p>
        <div class="mini">${Object.keys(KB).filter((f) => kbFor(KB[f].name) && KB[f].rule).slice(0, 8).map((f) => esc(KB[f].name)).join(" · ")}${nAuto > 8 ? " …" : ""}</div></button>
      <button class="route" id="ctb-rCustom">${GO_ICON}<h3>Custom</h3><p>Start from the knowledge base, or empty</p>
        <div class="mini">Write your own cell types and markers</div></button></div>`;
    bind("rAuto", () => { S.route = "auto"; save(); renderStep(); });
    bind("rCustom", (e) => { S.chooseFrom = S.route || null; S.choose = true; openBuilder(fromKB(KB_TREE), e.currentTarget); });
  } else if (S.route === "auto") {
    const types = fromKB(KB_TREE);
    const open = ungatedReads();
    b.innerHTML = strip() + `<div class="sg-wrap" id="ctb-sg"></div><div class="sg-detail" id="ctb-sgD"></div>
      ${ungatedNote(open)}
      <div><button class="lnk" id="ctb-callT" style="margin-left:-6px">Call${CHEV(!S.callOpen)}</button>${S.callOpen ? `<div class="call" style="margin-top:6px">${esc(callText().replace("workflow=text,\n    ", ""))}</div>` : ""}</div>
      <div class="row-actions"><button class="btn" id="ctb-rBack">Back</button><span class="sp"></span><button class="btn" id="ctb-rCust">Customize</button></div>`;
    mountGraph($$("sg"), types, $$("sgD"));
    bind("ugSet", () => checkGate(open[0]));
    bind("ugGmm", () => { S.ungated = "gmm"; save(); renderStep(); });
    bind("ugUndo", () => { S.ungated = null; save(); renderStep(); });
    bind("rBack", () => { S.route = null; save(); renderStep(); });
    bind("rCust", (e) => openBuilder(fromKB(KB_TREE), e.currentTarget));
    bind("callT", () => { S.callOpen = !S.callOpen; renderStep(); });
  } else if (S.route === "custom") {
    // the user's own tree, drawn like the Automatic graph: a click on a cell type opens the sheet on it, out of that node
    const open = customUngated();
    b.innerHTML = strip() + `<div class="sg-wrap editable" id="ctb-sg"></div>
      ${ungatedNote(open)}
      <div class="row-actions"><button class="btn" id="ctb-rBack">Automatic instead</button><span class="sp"></span><button class="btn" id="ctb-rEdit">Edit</button></div>`;
    mountGraph($$("sg"), S.model.types, null, (n, el) => { use(L); openBuilder(null, el, n && n.uid); });
    bind("rBack", () => { S.route = null; save(); renderStep(); });
    bind("rEdit", (e) => openBuilder(null, e.currentTarget));
    bind("ugSet", () => checkGate(open[0]));
    bind("ugGmm", () => { S.ungated = "gmm"; save(); renderStep(); });
    bind("ugUndo", () => { S.ungated = null; save(); renderStep(); });
  }
  bind("pT", (e) => { const a = e.currentTarget; togglePop(a, () => ctxPop(a, "tissue")); });
  bind("pD", (e) => { const a = e.currentTarget; togglePop(a, () => ctxPop(a, "disease")); });
  bind("pS", (e) => { const a = e.currentTarget; togglePop(a, () => ctxPop(a, "species")); });
  const mp = () => b.querySelector(".mp");
  bind("s1h", () => {
    if (S.matchOpen) concealH(mp(), () => { use(L); S.matchOpen = false; renderStep(); });
    else { S.matchOpen = true; renderStep(); revealH(mp()); }
  });
  if (S.matchOpen) {
    bind("mpMore", () => { S.matchMore = !S.matchMore; renderStep();
      if (S.matchMore) b.querySelectorAll("tr.named").forEach((tr, i) => anim(tr, [{ opacity: 0, transform: "translateY(-3px)" }, { opacity: 1, transform: "none" }], { duration: 220, delay: Math.min(i, 12) * 14, easing: EASE_OUT, fill: "backwards" })); });
    bind("mpOk", () => { S.matchOk = true; save(); concealH(mp(), () => { use(L); S.matchOpen = false; renderStep(); anim(b.querySelector(".stp.two"), [{ opacity: .45 }, { opacity: 1 }], { duration: 320 }); }); });
    b.querySelectorAll(".msel").forEach((x) => x.onclick = () => { use(L); togglePop(x, () => markerMenu(x, x.dataset.ch)); });
  }
  // a new route slides in under the strip
  if (routeChanged && L.drawn) b.querySelectorAll(".stp.two:not(.wait) > :not(.sh)")
    .forEach((el, i) => anim(el, [{ opacity: 0, transform: "translateY(6px)" }, { opacity: 1, transform: "none" }], { duration: 260, delay: i * 30, easing: EASE_OUT, fill: "backwards" }));
  L.drawn = true;
}
/* read-only rendered graph (Automatic) */
const SG = { W: 164, H: 44, CX: 178, RY: 78, PAD: 12 };
const SG_READ = 0.6;   // the smallest scale a tree opens at: names still read
function mountGraph(wrap, types, detail, open) {   // open(n, el): the step's own tree, where a click opens the sheet
  const L = CUR, onSheet = wrap.classList.contains("sheet");   // on the sheet: the whole page, no button to get there
  const sts = graphStates(!!open), stOf = (name) => sts.filter((s) => (name == null ? !s.on.length : s.on.some((o) => fold(o) === fold(name)))).map((st) => ({ st, children: [] }));
  // A type's states stand in one column under it, each below the last: side by side, 20 states made the tree
  // so wide that the large view drew it at a third of its size (2026-12-11).
  const stack = (list) => (list.length ? [list.reduceRight((below, s) => ({ ...s, children: below ? [below] : [] }), null)] : []);
  const conv = (n) => ({ n, children: [...n.children.map(conv), ...stack(stOf(n.name))] });
  const root = d3.hierarchy({ root: true, children: [...types.map(conv), ...stack(stOf(null))] });
  d3.tree().nodeSize([SG.CX, SG.RY]).separation((a, b) => (a.parent === b.parent ? 1 : 1.1))(root);
  const ns = root.descendants();
  const x0 = Math.min(...ns.map((d) => d.x)), w = Math.max(...ns.map((d) => d.x)) - x0 + SG.W, h = Math.max(...ns.map((d) => d.y)) + SG.H;
  let html = `<div class="grid"></div><div class="sg-in" style="width:${w}px;height:${h}px"><svg class="sg-e" width="${w}" height="${h}">`;
  root.links().forEach((l) => { const ax = l.source.x - x0 + SG.W / 2, ay = l.source.y + SG.H, bx = l.target.x - x0 + SG.W / 2, by = l.target.y, m = (ay + by) / 2;
    html += `<path data-t="${ns.indexOf(l.target)}"${l.target.data.st ? ' class="st"' : ""} d="M${ax},${ay}C${ax},${m} ${bx},${m} ${bx},${by}"/>`; });
  html += "</svg>";
  const nStates = ns.filter((d) => d.data.st).length;
  ns.forEach((d, i) => { const n = d.data.n, st = d.data.st, r = n ? effRule(n) : null;
    if (st) { html += `<div class="node sg state" data-i="${i}" style="left:${d.x - x0}px;top:${d.y}px" data-tip="${esc(st.name + ": " + st.rule)}"><div class="nm"><span>${esc(st.name)}</span></div><div class="rl">${tokensHTML(st.rule)}</div></div>`; return; }
    html += `<div class="node sg${n ? "" : " root"}" data-i="${i}" style="left:${d.x - x0}px;top:${d.y}px" data-tip="${n ? esc(n.name + (r ? ": " + r : "")) : ""}"><div class="nm">${n ? `<span>${esc(n.name)}</span>` : `${OLI.layers}<span>All cells</span>`}</div>
      <div class="rl">${!n ? `<span class="kbrule">${count(types)} cell types${nStates ? ` · ${nStates} state${nStates === 1 ? "" : "s"}` : ""}</span>` : r ? tokensHTML(r) : `<span class="kbrule">${n.children.length ? "through subtypes" : "no markers"}</span>`}</div></div>`; });
  wrap.innerHTML = html + `</div><div class="sg-info"></div><div class="sg-zoom"><button class="ibtn" data-z="in" title="Zoom in">${PLUS_ICON}</button><button class="ibtn" data-z="out" title="Zoom out">${MINUS_ICON}</button><i></i><button class="ibtn" data-z="fit" title="Fit">${FIT_ICON}</button>${open ? `<button class="ibtn" data-z="edit" data-tip="Edit">${EXPAND_ICON}</button>` : onSheet ? "" : `<button class="ibtn" data-z="full" data-tip="Open large">${EXPAND_ICON}</button>`}</div>`;
  const inner = wrap.querySelector(".sg-in"), info = wrap.querySelector(".sg-info");
  const z = d3.zoom().scaleExtent([0.3, 2.5]).filter((e) => !e.target.closest(".sg-zoom") && (!e.button || e.type === "wheel"))
    .on("zoom", (e) => { const t = e.transform; inner.style.transform = `translate(${t.x}px,${t.y}px) scale(${t.k})`; gridTo(wrap, t, 18); });
  const zs = d3.select(wrap).call(z).on("dblclick.zoom", null);
  // whole: every node in view, however small (the Fit button). Opening never goes below SG_READ: a tree of 36
  // types and states fitted to a step was specks on the dotted grid, which read as an empty chart (2026-12-11).
  // Wider than that, it opens on All cells, and pans. The large view (the sheet) always shows the whole tree.
  wrap._fit = (animate, whole) => {
    const full = onSheet, cw = wrap.clientWidth, floor = whole || full ? 0 : SG_READ;   // the large view has room for all of it
    if (!full) wrap.style.height = Math.min(480, Math.max(240, h * Math.max(floor, Math.min(1, (cw - 2 * SG.PAD) / w)) + 2 * SG.PAD)) + "px";
    const ch = wrap.clientHeight, k = Math.max(floor, Math.min(full ? 1.3 : 1, (cw - 2 * SG.PAD) / w, full ? (ch - 6 * SG.PAD) / h : Infinity));
    const tx = w * k <= cw ? (cw - w * k) / 2 : cw / 2 - (root.x - x0 + SG.W / 2) * k;
    const t = d3.zoomIdentity.translate(tx, Math.max(SG.PAD, (ch - h * k) / 2)).scale(k);
    (animate ? zs.transition().duration(dur(300)).ease(easeStd) : zs).call(z.transform, t);
  };
  wrap._fit(false); fitRules(wrap);
  // Drawn while its step was closed (no width yet): fitted when it first has one, or it opens on nothing.
  if (wrap._ro) wrap._ro.disconnect();
  if (window.ResizeObserver) {
    let had = wrap.clientWidth;
    wrap._ro = new ResizeObserver(() => { const cw = wrap.clientWidth; if (cw && !had) { wrap._fit(false); fitRules(wrap); } had = cw; });
    wrap._ro.observe(wrap);
  }
  wrap.querySelectorAll(".sg-zoom .ibtn").forEach((b) => b.onclick = () => {
    const a = b.dataset.z;
    if (a === "edit") open(null, wrap); else if (a === "fit") wrap._fit(true, true); else if (a === "full") { use(L); openGraph(types, wrap); }
    else zs.transition().duration(dur(200)).ease(easeStd).call(z.scaleBy, a === "in" ? 1.25 : 0.8); });
  const setInfo = (h, name) => [detail, info].forEach((el) => { if (!el) return;
    const p = name && PAPERS[fold(name)];
    el.innerHTML = h + (p ? `<button class="lnk papers">${p.n} paper${p.n === 1 ? "" : "s"}</button>` : "");
    const b = el.querySelector(".papers"); if (b) b.onclick = () => togglePop(b, () => papersPop(b, name, p)); });
  wrap.querySelectorAll(".node").forEach((el) => el.onclick = () => {
    if (open) { open(ns[+el.dataset.i].data.n || null, el); return; }
    wrap.querySelectorAll(".node.sel").forEach((x) => x.classList.remove("sel")); el.classList.add("sel");
    const d = ns[+el.dataset.i], n = d.data.n, st = d.data.st;
    const anc = new Set(n ? d.ancestors().map((a) => ns.indexOf(a)) : []);   // trace All cells down to it
    wrap.classList.toggle("tracing", !!n);
    const up = n && d.parent ? ns.indexOf(d.parent) : -1;
    wrap.querySelectorAll(".ptag").forEach((x) => x.remove());
    wrap.querySelectorAll(".node").forEach((x) => { const i = +x.dataset.i;
      x.classList.toggle("onpath", anc.has(i)); x.classList.toggle("parent", i === up);
      if (i === up) x.querySelector(".nm").insertAdjacentHTML("beforeend", PARENT_TAG); });
    wrap.querySelectorAll(".sg-e path").forEach((p) => p.classList.toggle("path", anc.has(+p.dataset.t)));
    if (st) { setInfo(`<b>${esc(st.name)}</b> ${tokensHTML(st.rule)}<span class="kbrule">a state of ${esc((d.ancestors().find((a) => a.data.n) || {}).data ? d.ancestors().find((a) => a.data.n).data.n.name : "any cell type")}</span>`, st.name); return; }
    if (!n) { setInfo(""); return; }
    const inh = d.ancestors().slice(1).map((a) => a.data.n && effRule(a.data.n)).filter(Boolean);
    setInfo(`<b>${esc(n.name)}</b> ${effRule(n) ? tokensHTML(effRule(n)) : '<span class="kbrule">through its subtypes</span>'}${inh.length ? `<span class="kbrule">inherits</span> <span class="muted-rule">${inh.map(tokensHTML).join(" ")}</span>` : ""}`, n.name);
  });
}
/* where the knowledge base read a cell type's markers */
function papersPop(anchor, name, p) {
  openPop(anchor, `<h4>${esc(name)}</h4>${p.top.map(([title, year, link]) => `<a href="${esc(link)}" target="_blank" rel="noopener">${esc(title)}${year ? `<span>${esc(year)}</span>` : ""}</a>`).join("")}
    ${p.n > p.top.length ? `<div class="dd-note">and ${p.n - p.top.length} more</div>` : ""}`, (d) => d.classList.add("papers-pop"));
}
const EXPAND_ICON = '<svg class="icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M9.5 2H14v4.5M14 2l-5 5M6.5 14H2V9.5M2 14l5-5"/></svg>';
const FIT_ICON = '<svg class="icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 6V2.5H6M10 2.5h3.5V6M13.5 10v3.5H10M6 13.5H2.5V10"/></svg>';
const PLUS_ICON = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M8 3.5v9M3.5 8h9"/></svg>';
const MINUS_ICON = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M3.5 8h9"/></svg>';
/* the canvas's dot grid follows the camera; at small scales every other dot goes, so it never turns to noise */
function gridTo(el, t, step) {
  const gr = el.querySelector(".grid"); if (!gr) return; const g = step * t.k * (t.k < .55 ? 2 : 1);
  if (gr._g !== g) { gr.style.backgroundSize = `${g}px ${g}px`; gr._g = g; }
  const m = (v) => (((v + 48) % g) + g) % g;   // the layer starts 48px out; shift it so a dot lands on the tree's origin
  gr.style.transform = `translate3d(${m(t.x)}px, ${m(t.y)}px, 0)`;
}
/* searchable marker menu (no native select); what SCIMAP Pro found for each text typed */
const FOUND = {};
const normName = (s) => s.toLowerCase().replace(/[\s\-_.()]/g, "");
function markerMenu(anchor, ch) {
  const r = MATCH_ROWS.find((x) => x.ch === ch), owner = CUR;
  const near = r.st === "check" ? (r.opts || []).map((o) => o[0]) : r.st === "matched" ? [r.to] : [];
  const draw = (q) => {
    const cur = S.match[ch] || "";
    const opt = (v, label, sub) => `<div class="opt${cur === v ? " on" : ""}" data-v="${esc(v)}">${esc(label)}${sub ? `<span class="sub">${esc(sub)}</span>` : ""}</div>`;
    if (!q.trim()) return (near.length ? `<div class="grp">${r.st === "check" ? "Closest" : "Matched"}</div>${near.map((n) => opt(n, n)).join("")}<div class="sepl"></div>` : "")
      + (cur && !near.includes(cur) && cur !== "not" ? opt(cur, cur) : "") + opt("not", "Not a marker") + opt("", "No match");
    const hits = FOUND[q.trim().toLowerCase()];
    if (!hits) return '<div class="dd-empty">Searching…</div>';
    return hits.length ? hits.map(([c, a]) => opt(c, c, a)).join("") : `<div class="dd-empty">No marker by that name</div>${opt("", "No match")}`;
  };
  openPop(anchor, `<input type="text" id="ctb-ddQ" placeholder="Search markers" autocomplete="off" spellcheck="false" aria-label="Search markers">
    <div class="optlist" id="ctb-ddL">${draw("")}</div><div class="dd-note">The knowledge base doesn't hold every marker. If yours isn't listed, leave it as No match.</div>`, (d) => {
    d.classList.add("dd");
    const q = d.querySelector("#ctb-ddQ"), L = d.querySelector("#ctb-ddL"); let hi = -1; q.focus();
    const mark = () => L.querySelectorAll(".opt").forEach((o, i) => { o.classList.toggle("hi", i === hi); if (i === hi) o.scrollIntoView({ block: "nearest" }); });
    const pick = (v) => { use(owner); S.match[ch] = v; S.matchTouched[ch] = true; closePop(); save(); renderStep(); reloadSoon(owner); };
    let wait = null;
    q.oninput = () => {
      L.innerHTML = draw(q.value); hi = q.value.trim() ? 0 : -1; mark();
      const v = q.value, k = v.trim().toLowerCase(); clearTimeout(wait);
      if (!k || FOUND[k]) return;
      wait = setTimeout(() => call(owner, "markers?q=" + encodeURIComponent(v.trim())).then((a) => a.markers || [], () => [])
        .then((m) => { FOUND[k] = m; if (q.value === v && q.isConnected) { L.innerHTML = draw(v); hi = 0; mark(); } }), 120);
    };
    q.onkeydown = (e) => { const os = L.querySelectorAll(".opt");
      if (e.key === "ArrowDown") { hi = Math.min(os.length - 1, hi + 1); mark(); e.preventDefault(); }
      else if (e.key === "ArrowUp") { hi = Math.max(0, hi - 1); mark(); e.preventDefault(); }
      else if (e.key === "Enter") { const o = os[Math.max(0, hi)]; if (o) pick(o.dataset.v); }
      else if (e.key === "Escape") closePop(); };
    L.onclick = (e) => { const o = e.target.closest(".opt"); if (o) pick(o.dataset.v); };
  });
}

/* tooltips drawn by the page, never the system's: every title="" becomes data-tip */
const untitle = (el) => { if (el.hasAttribute && el.hasAttribute("title")) { el.dataset.tip = el.getAttribute("title"); el.removeAttribute("title"); } };
let tipT = null;
function miniTree(list, depth = 0) {
  return list.map((n) => `<div style="padding-left:${depth * 18}px">${esc(n.name)} <span class="muted-rule">${effRule(n) ? tokensHTML(effRule(n)) : ""}</span></div>${miniTree(n.children, depth + 1)}`).join("") || '<span class="kbrule">Empty</span>';
}

/* ================= popovers ================= */
let popEl = null, popAnchor = null, popOutside = null;
function closePop() {
  if (popEl) { const d = popEl; popEl = null; popAnchor = null;   // it fades where it stands; the next one does not wait for it
    if (RM.matches) d.remove(); else { d.classList.add("out"); setTimeout(() => d.remove(), 110); }
    document.querySelectorAll(".olm.on").forEach((b) => b.classList.remove("on")); }
  if (popOutside) { document.removeEventListener("pointerdown", popOutside); popOutside = null; }
}
/* a context menu opens at the pointer: an anchor of no size */
const pointAnchor = (x, y) => ({ getBoundingClientRect: () => ({ left: x, right: x, top: y, bottom: y, width: 0, height: 0 }), contains: () => false });
function placePop(d, anchor) {
  const r = anchor.getBoundingClientRect(), w = d.offsetWidth, h = d.offsetHeight, over = Boolean(anchor.closest && anchor.closest(".c-tools")),   // the composer's menus open above it, never over what is typed
    below = !over && r.bottom + 6 + h <= innerHeight - 8;
  const left = Math.max(16, Math.min(r.left, innerWidth - w - 16));
  d.style.left = left + "px"; d.style.top = (below ? r.bottom + 6 : Math.max(8, r.top - h - 6)) + "px";
  // it grows out of its button
  d.style.setProperty("--dy", below ? "-4px" : "4px"); d.style.setProperty("--ox", Math.max(0, Math.min(w, r.left + r.width / 2 - left)) + "px"); d.style.setProperty("--oy", below ? "0px" : "100%");
}
function openPop(anchor, html, wire) {
  // the same button re-drawing its own popover (Settings after a toggle, Context into Tissue) swaps the content in place
  if (popEl && popAnchor === anchor) { const d = popEl; d.className = "pop sm-ctb-pop"; d.style.animation = "none"; d.innerHTML = html; wire && wire(d); placePop(d, anchor); return; }
  closePop(); const d = document.createElement("div"); d.className = "pop sm-ctb-pop"; d.innerHTML = html; LAYER().appendChild(d); popEl = d; popAnchor = anchor;
  wire && wire(d); placePop(d, anchor);
  if (anchor.classList && anchor.classList.contains("olm")) anchor.classList.add("on");
  const out = (e) => { if (popEl && !popEl.contains(e.target) && !anchor.contains(e.target)) closePop(); };
  popOutside = out; setTimeout(() => { if (popOutside === out) document.addEventListener("pointerdown", out); }, 0);
}
/* a second click on the button that opened a menu closes it */
function togglePop(anchor, open) { if (popEl && popAnchor === anchor) closePop(); else open(); }
function ctxPop(anchor, which, after) {
  if (which === "species") {
    // two species and none: chosen from the list, never typed
    const opts = ["Not set", ...SPECIES].map((y) => `<div class="opt${(S.species || "Not set") === y ? " on" : ""}" data-v="${esc(y)}">${esc(y)}${y === "Not set" ? '<span class="sub">general rules, as for human</span>' : ""}</div>`).join("");
    openPop(anchor, `<h4>Species</h4><div class="optlist">${opts}</div>`, (d) => {
      d.querySelector(".optlist").onclick = (e) => { const o = e.target.closest(".opt"); if (!o) return; setContext("species", o.dataset.v === "Not set" ? null : o.dataset.v); closePop(); after && after(); };
    });
    return;
  }
  const draw = (q) => {
    let groups;
    const said = (CUR && CUR.data && CUR.data.sample) || {};   // what gating was told for these projects
    if (which === "tissue") groups = [["From gating", said.tissue ? [said.tissue] : []], ["Common", TISSUES.common], ["All", TISSUES.all]];
    else groups = [["", ["None"]], ["From gating", said.disease ? [said.disease] : []], [S.tissue ? `Typical in ${S.tissue}` : "", DISEASES[S.tissue] || []], ["Other", DISEASES.other]];
    const seen = new Set(); const ql = q.toLowerCase();
    return groups.map(([g, xs]) => { const ys = xs.filter((x) => !seen.has(x) && x.toLowerCase().includes(ql)); ys.forEach((y) => seen.add(y));
      return ys.length ? (g ? `<div class="grp">${esc(g)}</div>` : "") + ys.map((y) => `<div class="opt${(which === "tissue" ? S.tissue : S.disease || "None") === y ? " on" : ""}" data-v="${esc(y)}">${esc(y)}</div>`).join("") : ""; }).join("")
      || `<div class="opt" data-v="${esc(q)}">Use “${esc(q)}”<span class="sub">no exact match</span></div>`;
  };
  openPop(anchor, `<h4>${which === "tissue" ? "Tissue" : "Disease"}</h4><input type="text" id="ctb-ctxQ" placeholder="Search" autocomplete="off"><div class="optlist" id="ctb-ctxL">${draw("")}</div>`, (d) => {
    const q = d.querySelector("#ctb-ctxQ"), L = d.querySelector("#ctb-ctxL"); q.focus();
    q.oninput = () => { L.innerHTML = draw(q.value); };
    L.onclick = (e) => { const o = e.target.closest(".opt"); if (!o) return; setContext(which, o.dataset.v === "None" ? null : o.dataset.v); closePop(); after && after(); };
  });
}
/* a new tissue, disease or species: SCIMAP Pro reads the knowledge base for it again, then the types it moves are named */
async function setContext(which, v) {
  const L = CUR;
  const before = new Set(); walk(S.model.types, (n) => { if (!n.rule && kbFor(n.name)) before.add(n.uid); });
  if (which === "tissue") S.tissue = v; else if (which === "disease") S.disease = v; else S.species = v;
  save(); renderStep();
  await loadData(L);
  use(L);
  let changed = []; walk(S.model.types, (n) => { if (!n.rule && before.has(n.uid) !== !!kbFor(n.name)) changed.push(n.name); });
  if (S.route === "custom" && SHEET && BL === L) { refresh(); toast(changed.length ? `${changed.length} cell type${changed.length > 1 ? "s" : ""} changed · ${changed.join(", ")}` : "No cell types changed"); }
  renderStep();
}
/** What "(likely)" means on a call, in the words the result's Check these list uses (labelbasis.py). */
const LIKELY_TIP = "A likely call is named from its own markers although a parent marker reads negative "
  + "(a CD8 T cell that is CD45-negative), so it is less certain. Merged, it counts as the type itself.";
/* what each level of caution does (sc.phenotype's `mode`), in a line under the choice */
const CAUTION = { Careful: "Recommended. A cell with mixed markers is named only when one type clearly fits.",
  Balanced: "Names more of the cells with mixed markers.",
  Exploratory: "Names the most cells. For ideas, not for counts." };
/* The side panel's Settings: what the sample is, how cells are called, what the calls are named, what the tree shows.
   A switch or a choice is painted where it stands, so its knob slides and the focus stays; only what changes the rows
   themselves (a new tissue, Borderline, Merge, Advanced) draws them again. */
function drawSettings(b) {
  const s = S.settings, L = CUR, merged = s.likely === "";
  const shape = JSON.stringify([L && L.cell && L.cell.id, S.tissue, S.disease, S.species, !!s.borderline, merged, !!S.advOpen]);
  const paint = () => {
    b.querySelectorAll(".tog[data-k]").forEach((x) => { x.classList.toggle("on", !!s[x.dataset.k]); x.setAttribute("aria-checked", !!s[x.dataset.k]); });
    b.querySelectorAll("#ctb-sMode button").forEach((x) => x.classList.toggle("on", x.textContent === s.mode));
    placeThumb($("sMode")); $("sModeSay").textContent = CAUTION[s.mode] || "";
  };
  if (b.dataset.shape === shape && $("sMode")) { paint(); return; }
  const had = b.contains(document.activeElement) ? document.activeElement.id : "";
  const pick = (id, k, v) => `<div class="cfg-row"><span class="cfg-k">${k}</span><button class="pick" id="ctb-${id}"><b>${esc(v)}</b>${CHEV(true)}</button></div>`;
  const sw = (k, name, say, extra = "") => `<div class="cfg-row"><span class="cfg-k">${name}${extra}<small>${say}</small></span><button class="tog" role="switch" data-k="${k}" id="ctb-t-${k}" aria-label="${name}"></button></div>`;
  const label = (id, name, say, v, off) => `<label class="cfg-row"><span class="cfg-k">${name}<small>${say}</small></span><input class="fld" type="text" id="ctb-${id}" value="${esc(v)}" spellcheck="false"${off ? " disabled" : ""}></label>`;
  b.innerHTML = `<div class="cfg">
    <section><h4>Sample</h4>
      ${pick("cT", "Tissue", S.tissue || "Not set")}${pick("cD", "Disease", S.disease || "None")}${pick("cS", "Species", S.species || "Not set")}</section>
    <section><h4>Naming cells</h4>
      <div class="cfg-col"><span class="cfg-k">Caution</span><div class="seg" id="ctb-sMode">${Object.keys(CAUTION).map((m) => `<button>${m}</button>`).join("")}</div><small id="ctb-sModeSay"></small></div>
      ${sw("kb", "Use the knowledge base", "Off: only the rules you wrote")}
      ${sw("kbStates", "Knowledge-base states", "Such as exhausted or proliferating")}
      ${sw("borderline", "Borderline cells", "Weighs markers that sit close to their gate", ' <span class="exp">Experimental</span>')}
      ${s.borderline && RELATIONS.length ? `<div class="rel">${RELATIONS.map(([r, src]) => `<div>${esc(r)}<span class="src">${esc(src)}</span></div>`).join("")}</div>` : ""}</section>
    <section><h4>Labels in the result</h4>
      ${label("lU", "Unknown", "No markers to name it by", s.unknown)}${label("lC", "Conflict", "Markers of two types", s.conflict)}${label("lL", "Likely", "Added to a less certain name", s.likely, merged)}
      <div class="cfg-row" data-tip="${esc(LIKELY_TIP)}"><span class="cfg-k">Merge likely cells<small>Counted as the type itself</small></span><button class="tog${merged ? " on" : ""}" role="switch" aria-checked="${merged}" id="ctb-lMerge" aria-label="Merge likely cells into their type"></button></div></section>
    <section><h4>Tree</h4>
      ${sw("ghosts", "Suggestions", "Dashed boxes for cell types to add")}</section>
    <section class="cfg-adv adv"><button class="lnk" id="ctb-advTog" aria-expanded="${!!S.advOpen}">Advanced${CHEV(!S.advOpen)}</button>${S.advOpen ? `<textarea class="fld" id="ctb-advT" spellcheck="false" aria-label="Advanced parameters for tl.autoPhenotype" placeholder="thresholds = &quot;fixed&quot;&#10;gate = 0.4">${esc(advText())}</textarea><div id="ctb-advM"></div>` : ""}</section>
  </div>`;
  b.dataset.shape = shape; paint();
  [["cT", "tissue"], ["cD", "disease"], ["cS", "species"]].forEach(([id, which]) => $(id).onclick = (e) => { const a = e.currentTarget; togglePop(a, () => ctxPop(a, which)); });
  $("sMode").querySelectorAll("button").forEach((x) => x.onclick = () => { s.mode = x.textContent; paint(); save(); });
  b.querySelectorAll(".tog[data-k]").forEach((x) => x.onclick = () => { const k = x.dataset.k; s[k] = !s[k]; refresh(); if (k === "kb") checkSoon(CUR); });
  $("lMerge").onclick = () => { s.likely = merged ? " (likely)" : ""; save(); drawSettings(b); };
  [["lU", "unknown"], ["lC", "conflict"], ["lL", "likely"]].forEach(([id, k]) => $(id).oninput = (e) => { s[k] = e.target.value; save(); });
  $("advTog").onclick = () => { S.advOpen = !S.advOpen; drawSettings(b); if (S.advOpen) { $("advT").focus({ preventScroll: true }); $("advTog").closest("section").scrollIntoView({ block: "nearest" }); } };
  const box = $("advT"), m = $("advM");
  if (box) { let wait = null; box.oninput = () => { clearTimeout(wait); wait = setTimeout(() => advSave(box.value, m), 350); }; advSave(box.value, m, false); }
  if (had) { const el = document.getElementById(had); if (el) el.focus({ preventScroll: true }); }
}
/* the side panel: the settings. The cog opens and closes it; the header's tissue opens it at the sample. */
function openSide() {
  $("side").classList.add("open"); $("bSide").classList.add("on"); $("bSide").setAttribute("aria-expanded", "true"); renderSide();
  requestAnimationFrame(() => { placeThumb($("sMode"), true); });
  if (S.view === "tree" && S.sel) setTimeout(() => { const p = lastPos[S.sel]; if (p && $("canvas")) ensureVisible(p); }, 280);
}
function closeSide() { closePop(); $("side").classList.remove("open"); $("bSide").classList.remove("on"); $("bSide").setAttribute("aria-expanded", "false"); }
/* Advanced: the step's own text for tl.autoPhenotype (params.advanced, the same box as under the step card),
   checked by the server against tl.autoPhenotype's signature; a wrong line keeps the step from running. */
const ADV_KEY = "tl.autoPhenotype";
function advText() { const L = CUR; return ((L && L.values && L.values.advanced) || {})[ADV_KEY] || ""; }
function advSave(text, m, store = true) {
  const L = CUR; if (!L || !L.ctx) return;
  if (store && text !== advText()) {
    const adv = Object.assign({}, (L.values && L.values.advanced) || {}, { [ADV_KEY]: text });
    L.values.advanced = adv; L.ctx.setParams(L.cell.id, { advanced: adv });
    const box = L.ctx.local(L.cell.id).adv;   // the card's Advanced box (scimapAdvanced.js) shows the same text
    if (box) { box.texts[ADV_KEY] = text; delete box.checks[ADV_KEY]; }
  }
  if (!text.trim()) { m.innerHTML = ""; return; }
  window.ScimapApi.checkAdvanced(L.ctx.nb.id, L.cell.id, ADV_KEY, text, paramsOf()).then((a) => {
    const c = a.check || { errors: [] };
    m.innerHTML = c.errors.length ? c.errors.map((e) => `<div class="err">Line ${e.line}: ${esc(e.message)}</div>`).join("")
      : `<div class="okm">Checked against ${ADV_KEY}</div>`;
  }, (err) => { m.innerHTML = `<div class="err">${esc(err.message)}</div>`; });
}
function runSummary(anchor) {
  const probs = allProblems(); const bad = probs.filter((p) => p.lvl === "bad");
  const open = customUngated();
  const nNotes = probs.length - bad.length;
  openPop(anchor, `<div class="runp">
    <div class="runh"><b>${count(S.model.types)} cell types</b>${bad.length ? `<span class="rn bad">${bad.length} to fix</span>` : ""}${nNotes ? `<span class="rn">${nNotes} note${nNotes > 1 ? "s" : ""}</span>` : ""}</div>
    ${probs.length ? `<div class="runl">${probs.slice(0, 5).map((p) => `<div class="${p.lvl}"><i></i><b>${esc(p.name)}</b><span>${esc(p.m)}</span></div>`).join("")}</div>` : ""}
    ${ungatedNote(open)}
    <div class="call">${esc(callText())}</div>
    <div class="row-actions"><span class="sp"></span><button class="btn primary" id="ctb-goRun"${bad.length ? " disabled" : ""}>Run</button></div></div>`, (d) => {
    d.querySelector("#ctb-goRun").onclick = () => { closePop(); runStep(); };
    const on = (id, fn) => { const el = d.querySelector("#ctb-" + id); if (el) el.onclick = fn; };
    // Use GMM gates / Set gates instead: the popover is drawn again with the choice (the tree's marks follow)
    const redo = (v) => { S.ungated = v; save(); refresh(); closePop(); runSummary(anchor); };
    on("ugGmm", () => redo("gmm"));
    on("ugUndo", () => redo(null));
    on("ugSet", () => { closePop(); checkGate(open[0]); });
  });
}

/* ================= builder ================= */
/* ================= the builder on the notebook's sheet (scimapSheet.js) ================= */
// The sheet grows out of what was clicked and shrinks back into the step's graph, redrawn with the edits first.
// Inside, the head fades in, the tree assembles from the top once the sheet has mostly grown, the composer rises.
let SHEET = null, BL = null;   // the open sheet, and the step it edits
let ARRIVE_LEAD = 0;           // ms the opening tree waits for the sheet to grow
let MAIN = null, HEAD = [], TITLE = null;   // the builder's own nodes: made once, moved into each sheet

/* origin: the element that was clicked; the sheet grows out of it. sel: a cell type to open on (a node of the step's graph). */
function openBuilder(types, origin, sel) {
  const L = CUR; if (!L || !L.data) return;
  if (SHEET && (!SHEET.el.isConnected || SHEET.closing || SHEET.closed)) {
    // A sheet that went without closing (the page torn down under it): gone. Its unanswered choice goes with it,
    // so the step offers Custom and Start empty again (owner 2026-12-17).
    SHEET = null; BL = null;
    if (S.choose && !types) { S.choose = false; S.route = S.chooseFrom || null; }
  }
  const open = !!SHEET;   // already open (Start empty in the chooser): only the tree is replaced
  if (types) { S.model = { types, states: S.model.states && S.model.states.length ? S.model.states : [] }; S.undo = []; S.redo = []; S.collapsed = new Set(); }
  S.route = "custom"; S.sel = sel || null; C.target = S.sel; C.mode = sel ? "edit" : "add"; C.draft = ""; C.at = false;
  if (sel) { const n = find(sel).n; C.draft = `${n.name}: ${effRule(n) || ""}`; }
  build();
  // the tree assembles from the top on every open
  // by reference: between opens the builder's nodes are out of the document, where "#ctb-world" finds nothing
  lastPos = {}; d3.select($("world")).selectAll("div.node").remove(); d3.select($("edges")).selectAll("path").remove();
  if (!open) {
    BL = L; told("open");
    // the notebook on screen: a step drawn before the notebook was drawn again keeps the old one in its ctx
    const ws = WS && WS.root && !WS.root.isConnected && window.__scimap ? window.__scimap : WS;
    let sheet = null;
    sheet = SHEET = window.ScimapSheet.open(ws, {
      label: "Cell types", cls: "sm-ctb sm-ctb-sheet", origin,
      head: [TITLE, ...HEAD], body: MAIN, focus: $("cIn"),
      closeTo: () => (S.route === "custom" ? $$("sg") : $$("rCustom")),
      onEscape: escapeInside,
      onClose: () => {
        closePop(); if (tipEl) tipEl.hidden = true; use(BL);
        if (S.choose) { S.choose = false; S.route = S.chooseFrom || null; }
        save(false); renderStep();   // the step under the sheet already shows the edited tree
      },
      // only this sheet's own state: a sheet that finishes closing after the next one opened leaves that one be
      onClosed: () => { if (SHEET === sheet) { SHEET = null; BL = null; } },
      returnFocus: () => $$("rEdit") || $$("rCustom"),
    });
    SHEET.el.id = "ctb-builder";
    SHEET.head.classList.add("bar");
    ARRIVE_LEAD = SHEET.grew && !RM.matches ? 220 : 0;
    if (SHEET.grew) anim($("composer"), [{ opacity: 0, translate: "0 14px" }, { opacity: 1, translate: "0 0" }], { duration: 300, delay: 320, easing: EASE_OUT, fill: "backwards" });
  }
  save(); renderStep(); refresh(); ARRIVE_LEAD = 0;
  placeThumb($("bView"), true); fitWhenSized(SHEET, 30);
  if (S.choose) { $("chCust").focus({ preventScroll: true }); offerTemplates(); readTemplates().then(offerTemplates, () => { /* the other ways to start are there */ }); return; }
  const t = $("cIn"); t.focus({ preventScroll: true }); t.setSelectionRange(t.value.length, t.value.length);
}
/* The Automatic graph on the sheet: the same read-only tree with the whole page to read it, grown out of the
   step's graph and shrunk back into it. Customize turns it into the builder in place. */
let GSHEET = null;
function openGraph(types, origin) {
  const L = CUR; if (!L || !L.data) return;
  build();
  const mk = (tag, cls, html) => { const e = document.createElement(tag); e.className = cls; if (html) e.innerHTML = html; return e; };
  const n = count(types), where = S.disease || S.tissue;
  const title = window.ScimapSheet.title(TITLE.querySelector("svg").cloneNode(true), "Cell types",
    `Automatic · ${n} cell type${n === 1 ? "" : "s"}${where ? " · " + where : ""}`);
  const cust = mk("button", "btn", "Customize"), shut = mk("button", "btn primary done", "Done");
  shut.dataset.tip = "Done  Esc";
  const body = mk("div", "gmain"), wrap = mk("div", "sg-wrap sheet"); body.appendChild(wrap);
  const sheet = GSHEET = window.ScimapSheet.open(WS, {
    label: "Cell types", cls: "sm-ctb sm-ctb-sheet sm-ctb-graph", origin,
    head: [title, mk("span", "sp"), cust, shut], body, focus: shut,
    closeTo: () => { use(L); return $$("sg"); },
    onClosed: () => { if (GSHEET === sheet) GSHEET = null; },
  });
  mountGraph(wrap, types, null); watchTitles(body);
  shut.onclick = () => sheet.close();
  cust.onclick = () => { use(L); openBuilder(fromKB(KB_TREE), null); };
}
/* Escape inside the sheet: the first one clears (a drag, a popover, the syntax panel, a selection, a field), the
   next one closes the sheet. True when this one was used here. */
function escapeInside() {
  if (TD || popEl) return true;
  const ae = document.activeElement, inField = ae === $("cIn");
  if ($("syn") && !$("syn").hidden) { setSyn(false); return true; }
  if (multiSize()) { clearMulti(); return true; }
  if (S.sel || C.target || C.at || C.mode !== "add") { if (!inField) { C.stateEdit = null; select(null); } return true; }
  if (ae && /^(INPUT|TEXTAREA)$/.test(ae.tagName) && ae.value) return true;   // the field's own Escape clears it
  return false;
}
function closeBuilder() { if (SHEET) SHEET.close(); }
function leaveChooser(then) { const a = anim($("chooser"), [{ opacity: 1 }, { opacity: 0, transform: "scale(.985)" }], { duration: 140, easing: EASE_IN, fill: "forwards" }); after(a, 140, () => { if (a) a.cancel(); then(); }); }
/* segmented controls slide a thumb to the chosen option */
function placeThumb(seg, instant) {
  if (!seg) return; let th = seg.querySelector(".thumb");
  if (!th) { th = document.createElement("i"); th.className = "thumb"; seg.prepend(th); seg.classList.add("has-thumb"); instant = true; }
  const b = seg.querySelector("button.on"); if (!b || !b.offsetWidth) return;
  if (instant) th.style.transition = "none";
  th.style.left = b.offsetLeft + "px"; th.style.width = b.offsetWidth + "px";
  if (instant) { void th.offsetWidth; th.style.transition = ""; }
}
const cap = (s) => s.trim().replace(/^\w/, (c) => c.toUpperCase());
async function loadFile(f) {
  const L = CUR; let found; const text = await f.text();
  try {
    if (/\.json$/i.test(f.name)) {
      const j = JSON.parse(text), conv = (x) => ({ name: String(x.name), rule: x.rule || null, children: (x.children || []).map(conv) });
      const types = (Array.isArray(j) ? j : j.types || []).map(conv), rows = [];
      walk(types, (n, p) => rows.push({ parent: p ? p.name : "all", name: n.name, rule: n.rule, kb: !n.rule }));
      found = { rules: rows, states: (j.states || []).map((s) => ({ name: s.name, rule: s.rule, on: s.on || [] })), tissue: j.tissue, disease: j.disease, species: j.species };
    } else {
      // workflow text or an sc.phenotype table: SCIMAP Pro reads it
      found = await call(L, "read", { text });
      const t = text.match(/@tissue\s+([^@\n]+)/), d = text.match(/@disease\s+([^@\n]+)/), sp = text.match(/@species\s+([^@\n]+)/);
      if (t) found.tissue = cap(t[1].trim()); if (d) found.disease = cap(d[1].trim()); if (sp) found.species = sp[1];
    }
  } catch (err) { use(L); toast(`Couldn't read ${f.name}: ${err.message}`); return; }
  use(L); applyFound(found, f.name);
}
/* cell types read from a file or a template, in place of the current ones (one undo brings them back) */
function applyFound(found, from) {
  const m = modelFrom({ rules: found.rules || [], states: found.states || [] });
  if (!m.types.length) { toast(`No cell types in ${from}`); return; }
  commit(); S.model = m; S.choose = false; S.sel = null; C.mode = "add"; C.target = null; C.draft = ""; C.at = false;
  if (found.tissue) S.tissue = found.tissue; if (found.disease) S.disease = found.disease; if (speciesName(found.species)) S.species = speciesName(found.species);
  refresh(); requestAnimationFrame(() => fit()); toast(`Loaded ${count(m.types)} cell types from ${from} · ⌘Z undoes`);
}
/* the cell types as a file: the workflow text, the tree, or a picture of the graph */
function downloadAs(kind) {
  const save = (name, blob) => window.ScimapPlots.download(name, blob);
  if (kind === "txt") save("cell-types.txt", new Blob([textOf() + "\n"], { type: "text/plain" }));
  else if (kind === "json") {
    const strip = (list) => list.map((n) => ({ name: n.name, rule: n.rule, children: strip(n.children) }));
    save("cell-types.json", new Blob([JSON.stringify({ tissue: S.tissue, disease: S.disease, species: S.species ? S.species.toLowerCase() : null, types: strip(S.model.types), states: S.model.states }, null, 2) + "\n"], { type: "application/json" }));
  } else graphPicture().then((blob) => save("cell-types.png", blob), () => toast("Couldn't draw the picture"));
}
/* the tree as it is laid out on the canvas, drawn again as an image at twice the size */
function graphPicture() {
  const pos = lastPos, keys = Object.keys(pos);
  if (!keys.length) return Promise.reject(new Error("empty"));
  const xs = keys.map((k) => pos[k].x), ys = keys.map((k) => pos[k].y), pad = 24;
  const x0 = Math.min(...xs) - pad, y0 = Math.min(...ys) - pad, w = Math.max(...xs) + NODE_W + pad - x0, h = Math.max(...ys) + NODE_H + pad - y0;
  const cv = document.createElement("canvas"), k = 2; cv.width = w * k; cv.height = h * k;
  const g = cv.getContext("2d"); g.scale(k, k); g.translate(-x0, -y0);
  g.fillStyle = "#ffffff"; g.fillRect(x0, y0, w, h);
  const font = getComputedStyle($("canvas")).fontFamily;
  const nodes = [{ uid: "root", name: "All cells", rule: `${count(S.model.types)} cell types` }];
  walk(S.model.types, (n, p) => nodes.push({ uid: n.uid, parent: p ? p.uid : "root", name: n.name, rule: effRule(n) || (n.children.length ? "through subtypes" : "") }));
  g.strokeStyle = "#c6cdd8"; g.lineWidth = 1.25;
  nodes.forEach((n) => { if (!n.parent || !pos[n.uid] || !pos[n.parent]) return;
    const s = pos[n.parent], t = pos[n.uid], ax = s.x + NODE_W / 2, ay = s.y + NODE_H, bx = t.x + NODE_W / 2, by = t.y, my = (ay + by) / 2;
    g.beginPath(); g.moveTo(ax, ay); g.bezierCurveTo(ax, my, bx, my, bx, by); g.stroke(); });
  nodes.forEach((n) => { const p = pos[n.uid]; if (!p) return;
    g.fillStyle = "#ffffff"; g.strokeStyle = "#e4e7ee"; g.beginPath(); g.roundRect(p.x, p.y, NODE_W, NODE_H, 8); g.fill(); g.stroke();
    g.fillStyle = "#1d2939"; g.font = `600 12px ${font}`; g.fillText(n.name, p.x + 10, p.y + 20, NODE_W - 20);
    g.fillStyle = "#526075"; g.font = `11px ${font}`; g.fillText(n.rule || "", p.x + 10, p.y + 37, NODE_W - 20); });
  return new Promise((res, rej) => cv.toBlob((b) => (b ? res(b) : rej(new Error("no picture"))), "image/png"));
}
function refresh(keepComposer) {
  const nT = count(S.model.types); if (TITLE) TITLE.setSub(S.choose ? "Custom" : `Custom · ${nT || "no"} cell type${nT === 1 ? "" : "s"}`);
  save();
  $("bCtx").innerHTML = `${esc([S.tissue, S.disease, S.species].filter(Boolean).join(" · ") || "Set the tissue")}`;
  if (SHEET) SHEET.el.classList.toggle("choosing", !!S.choose); $("chooser").hidden = !S.choose;
  const probs = allProblems(), bad = probs.filter((p) => p.lvl === "bad");
  const ph = bad.length ? `<button class="probs" id="ctb-pp">${bad.length} to fix</button>` : "";
  if ($("bProbs").dataset.h !== ph) { $("bProbs").innerHTML = ph; $("bProbs").dataset.h = ph; }   // redrawn only when it changes, so it pops in once
  if (bad.length) { const b0 = bad[0]; $("pp").onclick = () => (b0.si != null ? startState(b0.si) : select(b0.uid)); }
  $("bUndo").disabled = !S.undo.length; $("bRedo").disabled = !S.redo.length;
  $("canvas").hidden = S.view !== "tree"; $("zoombar").hidden = S.view !== "tree"; $("outline").hidden = S.view !== "outline";
  $("emptyHint").hidden = true;   // "All cells" is always on the canvas
  STAGE.classList.toggle("olv", S.view === "outline"); $("states").hidden = S.view === "outline"; placeKey();
  if (S.view === "tree") drawTree(); else drawOutline();
  drawStates(); drawKey(); renderComposer(keepComposer); renderSide();
  const ch = $("composer").offsetHeight; if (ch) STAGE.style.setProperty("--ch", ch + "px");   // the outline ends above the composer
}
/* the key sits low-left while the composer clears it: the 760px composer plus a 320px key strip each side needs 1400px */
function placeKey() { const w = STAGE.clientWidth; if (!w) return; STAGE.classList.toggle("ktop", S.view === "outline" ? w < 980 : w < 1400); }
const CHEV = (up) => `<svg class="kchev${up ? " up" : ""}" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5"><path d="m2 4 3 3 3-3"/></svg>`;

/* ---- floating key: what a rule accepts ---- */
let keyOpen = false; try { keyOpen = localStorage.getItem("cellKeyShown") === "1"; } catch (e) {}   // closed until opened, then as left
const KEY_ICON = '<svg class="ki" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4"><rect x="1.5" y="3.5" width="13" height="9" rx="2"/><path d="M4 6.5h1M7 6.5h2M11 6.5h1M4.5 9.5h7"/></svg>';
function drawKey(animIn) {
  const k = $("keyf"); STAGE.classList.toggle("kon", keyOpen);
  // the pill stays put; the card opens above it, and the same pill closes it
  const pill = `<button class="keyb${keyOpen ? " on" : ""}" id="ctb-keyT" aria-expanded="${keyOpen}" aria-label="${keyOpen ? "Hide key" : "Show key"}">${KEY_ICON}<span>Key</span>${CHEV(keyOpen)}</button>`;
  if (!keyOpen) { k.innerHTML = pill; }
  else {
    // what you type, symbols highlighted, with a plain reading beneath
    const typed = (t) => esc(t)
      .replace(/(\+\/-|±|\+|-)(?=[\s,;)]|$)/g, (m) => `<i class="${m === "+" ? "y-p" : m === "-" ? "y-n" : "y-e"}">${m === "-" ? "−" : m}</i>`)
      .replace(/\b(or|and)\b/g, '<i class="y-w">$1</i>').replace(/([(),;])/g, '<i class="y-s">$1</i>');
    const row = (ex, reading, alt) => `<div class="kr"><div class="kc"><code class="kx">${typed(ex)}</code>${alt ? `<span class="kn">${alt}</span>` : ""}</div><div class="km">${reading}</div></div>`;
    k.innerHTML = `<div class="keyc${animIn ? " in" : ""}">
      <div class="kg"><div class="ks">One marker</div>
        ${row("CD3e+", "has CD3e")}${row("CD4-", "lacks CD4")}
        ${row("CD45±", "CD45 not needed here, even if a parent needs it", "or CD45+/-")}</div>
      <div class="kg"><div class="ks">Combine markers</div>
        ${row("CD3e+, CD8a+", "has both", "or CD3e+ and CD8a+")}
        ${row("CD68+ or CD163+", "has at least one")}
        ${row("(CD68+ or CD163+), CD3e-", "brackets first: has CD68 or CD163, and lacks CD3e")}
        ${row("(CD4+, FOXP3+) or (CD8a+, GZMB+)", "either CD4 with FOXP3, or CD8a with GZMB")}</div></div>` + pill;
  }
  // the card folds into its pill before it goes, and grows out of it when it comes back
  $("keyT").onclick = () => {
    const flip = () => { keyOpen = !keyOpen; try { localStorage.setItem("cellKeyShown", keyOpen ? "1" : "0"); } catch (e) {} drawKey(true);
      if (S.view === "outline") { const ch = $("composer").offsetHeight; if (ch) STAGE.style.setProperty("--ch", ch + "px"); } };
    const card = k.querySelector(".keyc");
    if (card && !RM.matches) { card.classList.remove("in"); card.classList.add("out"); setTimeout(flip, 130); } else flip();
  };
}

/* ---- marker syntax, attached to the composer: click a symbol to insert it at the cursor ---- */
let synOpen = false; try { synOpen = localStorage.getItem("cellSynOpen") === "1"; } catch (e) {}   // extra help, closed until clicked
const SYN = [  // [inserts, shown, name, example · reading, colour]
  ["+", "+", "Positive", "CD3e+ · has CD3e", "y-p"],
  ["-", "−", "Negative", "CD4− · lacks CD4", "y-n"],
  ["±", "±", "Ignore marker", "CD45± · CD45 not needed here, even if a parent needs it. Also written +/-", "y-e"],
  null,
  [",", ",", "AND", "CD3e+, CD8a+ · has both. Also written “and”", ""],
  ["or", "or", "OR", "CD68+ or CD163+ · has at least one", ""],
  ["()", "( )", "Group conditions", "(CD68+ or CD163+), CD3e− · brackets first: CD68 or CD163, and no CD3e", ""],
  ["() or ()", "( ) or ( )", "Either of two", "(CD4+, FOXP3+) or (CD8a+, GZMB+) · either CD4 with FOXP3, or CD8a with GZMB", ""],
];
const INFO_ICON = '<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.3"><circle cx="8" cy="8" r="6.2"/><path d="M8 7.2v4M8 4.9v.1" stroke-linecap="round"/></svg>';
function drawSyntax() {
  const p = $("syn"), t = $("cIn"); p.hidden = !synOpen || t.disabled; $("cSyn").setAttribute("aria-expanded", String(synOpen)); $("cSyn").classList.toggle("on", synOpen);
  if (p.hidden) return;
  p.innerHTML = `<div class="syn-h"><b>Marker syntax</b><button class="syn-x" id="ctb-synX" aria-label="Close">
      <svg viewBox="0 0 12 12" width="11" height="11" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M2.5 2.5l7 7M9.5 2.5l-7 7"/></svg></button></div>
    <div class="syn-sub">Click a symbol to insert it.</div>`
    + SYN.map((r) => r ? `<button class="syn-r" data-s="${esc(r[0])}" aria-label="Insert ${esc(r[2])}"><span class="syn-k ${r[4]}">${esc(r[1])}</span><span class="syn-l">${esc(r[2])}</span>
      <span class="syn-i" data-tip="${esc(r[3])}">${INFO_ICON}</span></button>` : '<div class="syn-sep"></div>').join("");
  p.classList.remove("up"); if (p.getBoundingClientRect().right > STAGE.getBoundingClientRect().right - 8) p.classList.add("up");   // no room on the right: above
  p.querySelectorAll(".syn-r").forEach((b) => { b.onmousedown = (e) => e.preventDefault(); b.onclick = () => insertSyntax(b.dataset.s); });  // the caret stays in the input
  $("synX").onclick = () => setSyn(false);
}
function setSyn(on) { synOpen = on; try { localStorage.setItem("cellSynOpen", on ? "1" : "0"); } catch (e) {} drawSyntax(); }
function insertSyntax(sym) {
  const t = $("cIn"); if (t.disabled) return;
  const v = t.value, s = t.selectionStart ?? v.length, e = t.selectionEnd ?? v.length, before = v.slice(0, s);
  let ins, caret = null;
  if (sym === "()") { const sel = v.slice(s, e); ins = `(${sel})`; caret = sel ? s + ins.length : s + 1; }
  else if (sym === "() or ()") { const sel = v.slice(s, e); ins = `(${sel}) or ()`; caret = sel ? s + ins.length - 1 : s + 1; }   // into the empty bracket
  else if (sym === "," || sym === ";") ins = sym + " ";
  else if (sym === "or") ins = (before && !/\s$/.test(before) ? " " : "") + "or ";
  else ins = sym;
  t.value = before + ins + v.slice(e); caret = caret ?? s + ins.length;
  t.focus(); t.setSelectionRange(caret, caret); C.draft = t.value; C.flash = [s, s + ins.length]; autosize(); preview();
}

/* ---- tree ---- */
const NODE_W = 196, NODE_H = 50, COL = 212, ROW = 96;   // top down: COL = sibling spacing, ROW = level spacing
const zoom = d3.zoom().scaleExtent([0.3, 2]).filter((e) => e.type === "wheel" || (!e.target.closest(".node") && !e.shiftKey))
  .on("zoom", (e) => { const t = e.transform; $("world").style.transform = `translate(${t.x}px,${t.y}px) scale(${t.k})`; gridTo($("canvas"), t, 20); });
let lastPos = {};
/* The box of the cell type being written, under the box it will belong to: `{p}`, that parent's uid or "root". It
   stands there as soon as a parent was picked for it (a box's +, Add subtype), and otherwise from the first letter. */
function draftAt() {
  const t = C.target ? find(C.target) : null, typed = !!(C.draft || "").trim();
  if (S.choose || multiSize()) return null;
  if (C.mode === "add") return t || typed || C.at ? { p: t ? t.n.uid : "root" } : null;
  if (C.mode === "next") return t && typed ? { p: t.p ? t.p.uid : "root" } : null;
  if (C.mode === "name") return { p: C.addParent && find(C.addParent) ? C.addParent : "root" };
  return null;
}
function draftHTML() {
  const v = (C.draft || "").replace(/\s+$/, ""); let name = "", rule = "";
  if (v.includes("\n")) { const k = count(parseIndented(v.replace(/\t/g, "    "))); name = `${k} cell type${k === 1 ? "" : "s"}`; }
  else if (C.mode === "name") { name = v.trim(); rule = C.pendingRule; }
  else { [name, rule] = splitLine(v); if (rule === null && looksLikeRule(name)) { rule = name; name = ""; } }
  if (!rule && name) { const k = kbFor(name); rule = k && k.rule; }
  return `<div class="nm"><span${name ? "" : ' class="none"'}>${esc(name || "New cell type")}</span></div><div class="rl">${rule ? tokensHTML(rule) : ""}</div>`;
}
let drawnDraft = null;   // the parent the tree's draft box was drawn under
/* on every letter: the text of the box; the tree is laid out again only when the box comes, goes or changes parent */
function syncDraft() {
  if (S.view !== "tree" || !lastPos.root) return;
  const d = draftAt();
  if ((d && d.p) !== drawnDraft) { drawTree(); return; }
  const el = d && $("world").querySelector(".node.draft:not(.leaving)"); if (!el) return;
  el.innerHTML = draftHTML(); fitRule(el.querySelector(".rl"));
}
function layoutData() {
  const sel = S.sel, dr = draftAt(); drawnDraft = dr && dr.p; if (dr) S.collapsed.delete(dr.p);
  const draft = (p) => (dr && dr.p === p ? [{ uid: "draft", draft: true }] : []); const ghosts = S.settings.ghosts && S.settings.kb ? (sel ? suggestChildren(sel) : (S.model.types.length ? [] : suggestChildren(null))).slice(0, 4) : [];
  const conv = (n) => ({ uid: n.uid, n, children: S.collapsed.has(n.uid) ? [] : [...n.children.map(conv), ...draft(n.uid), ...(n.uid === sel ? ghosts.map((g) => ({ uid: "g:" + g, ghost: g, parent: n.uid })) : [])] });
  return { uid: "root", children: [...S.model.types.map(conv), ...draft("root"), ...(!sel ? ghosts.map((g) => ({ uid: "g:" + g, ghost: g, parent: null })) : [])] };
}
const curve = (s, t) => { const x1 = s.x + NODE_W / 2, y1 = s.y + NODE_H, x2 = t.x + NODE_W / 2, y2 = t.y, ym = (y1 + y2) / 2; return `M${x1},${y1}C${x1},${ym} ${x2},${ym} ${x2},${y2}`; };
const stub = (s) => curve(s, { x: s.x, y: s.y + NODE_H });   // an edge of no length at a node's foot: where an edge grows from and shrinks back to
function drawTree() {
  const root = d3.hierarchy(layoutData());
  d3.tree().nodeSize([COL, ROW]).separation((a, b) => (a.parent === b.parent ? 1 : 1.15))(root);
  const nodes = root.descendants();
  const pos = {}; nodes.forEach((d) => { pos[d.data.uid] = { x: d.x, y: d.y }; });
  const prev = lastPos, first = !prev.root, T = dur(280);
  // keep the selected node where it was on screen; one that has just been made is brought into view instead (below)
  const a = S.sel && prev[S.sel] && pos[S.sel] ? S.sel : null; let panned = false;
  if (a) { const dx = pos[a].x - prev[a].x, dy = pos[a].y - prev[a].y; if (dx || dy) { canvasSel.transition().duration(T).ease(easeStd).call(zoom.translateBy, -dx, -dy); panned = true; } }
  lastPos = pos;
  // something new grows out of the nearest ancestor that was already drawn (a suggestion taken grows where the suggestion stood);
  // something removed goes back into the nearest ancestor that stays
  const from = (d) => { if (d.data.n && d.data.uid === S.sel && prev.draft && !pos.draft) return prev.draft; const g = d.data.n && prev["g:" + d.data.n.name]; if (g) return g; for (let p = d.parent; p; p = p.parent) if (prev[p.data.uid]) return prev[p.data.uid]; return pos[d.data.uid]; };
  const into = (d) => { if (d.data.ghost || d.data.draft) return null; for (let p = d.parent; p; p = p.parent) if (pos[p.data.uid]) return pos[p.data.uid]; return null; };
  const world = d3.select($("world"));
  const onPath = new Set(S.sel ? ["root", ...pathOf(S.sel).map((x) => x.uid)] : []);   // All cells down to the selected node
  $("world").classList.toggle("tracing", !!S.sel);
  const probsBy = {}; walk(S.model.types, (n, p) => { probsBy[n.uid] = problemsOf(n, p); });
  const sel = world.selectAll("div.node:not(.leaving)").data(nodes, (d) => d.data.uid).join(
    (enter) => enter.append("div").attr("class", "node").each(function (d) {
      const f = first ? pos[d.data.uid] : from(d); this.style.left = f.x + "px"; this.style.top = f.y + "px"; this._enter = true; this._delay = first ? ARRIVE_LEAD + d.depth * 45 : 0; }),
    (update) => update,
    (exit) => exit.each(function (d) {
      const el = this, t = into(d); el.classList.add("leaving"); el.onclick = el.onpointerdown = el.oncontextmenu = null;
      if (t) { el.style.left = t.x + "px"; el.style.top = t.y + "px"; } setTimeout(() => el.remove(), T + 20); }));
  // the parent: of the cell type being written, else of the chosen one
  const chosen = S.sel ? find(S.sel) : null, up = drawnDraft || (chosen ? (chosen.p ? chosen.p.uid : "root") : null);
  sel.each(function (d) {
    const el = this, D = d.data, ent = el._enter; el._enter = false; el.dataset.u = D.uid;
    const enterCls = "";
    if (ent) requestAnimationFrame(() => { if (!el.isConnected) return; const to = getComputedStyle(el).opacity;   // to what it will rest at (a traced-off node rests dimmed)
      anim(el, [{ opacity: 0, transform: "scale(.92)" }, { opacity: to, transform: "none" }], { duration: 280, delay: el._delay || 0, easing: EASE_OUT, fill: "backwards" }); });
    if (D.uid === "root") {
      el.className = "node root" + (!S.sel && !multiSize() ? " sel" : " onpath") + (up === "root" ? " parent" : "") + enterCls; el.title = "All cells";
      el.innerHTML = `<div class="nm">${OLI.layers}<span>All cells</span>${up === "root" ? PARENT_TAG : ""}</div><div class="rl"><span class="kbrule">${count(S.model.types) || "No"} cell type${count(S.model.types) === 1 ? "" : "s"}</span></div>${stateTags(null)}`;
      el.insertAdjacentHTML("beforeend", addKnob("a cell type"));
      el.onclick = (e) => { e.stopPropagation(); const st = e.target.closest(".stag"); if (st) { startState(+st.dataset.si); return; }
        if (e.target.closest(".nadd")) { addMode(null); return; } select(null); };
      el.onpointerdown = null; el.oncontextmenu = (e) => { e.preventDefault(); e.stopPropagation(); addMenu(pointAnchor(e.clientX, e.clientY)); };
      return;
    }
    if (D.draft) {
      el.className = "node ghost draft" + enterCls; el.title = ""; el.innerHTML = draftHTML();
      el.onclick = (e) => { e.stopPropagation(); $("cIn").focus(); };
      el.onpointerdown = el.oncontextmenu = null; return;
    }
    if (D.ghost) {
      const k = kbFor(D.ghost); el.className = "node ghost" + enterCls; el.title = "Add " + D.ghost;
      el.innerHTML = `<div class="nm"><span><span class="plus">+</span> ${esc(D.ghost)}</span></div><div class="rl muted-rule">${k && k.rule ? tokensHTML(k.rule) : ""}</div>`;
      el.onclick = (e) => { e.stopPropagation(); commit(); const nn = newNode(k.name, null); addUnder(D.parent, nn); select(nn.uid); };
      el.onpointerdown = el.oncontextmenu = null; return;
    }
    const n = D.n, pr = probsBy[n.uid] || [], bad = pr.some((p) => p.lvl === "bad"), warn = !bad && pr.length;
    const k = kbFor(n.name), r = n.rule || (k && k.rule) || "", shut = S.collapsed.has(n.uid);
    el.className = "node" + (S.sel === n.uid ? " sel" : "") + (S.multi && S.multi.has(n.uid) ? " msel" : "") + (onPath.has(n.uid) ? " onpath" : "") + (up === n.uid ? " parent" : "") + (bad ? " bad" : warn ? " warn" : "") + enterCls;
    el.title = pr.map((p) => p.m).join("\n") || (r ? `${n.name}: ${r}` : n.name);
    el.innerHTML = `<div class="nm"><span>${esc(n.name)}</span>${up === n.uid ? PARENT_TAG : ""}</div>
      <div class="rl${n.rule ? "" : " muted-rule"}">${r ? tokensHTML(r) : `<span class="kbrule">${n.children.length ? "through subtypes" : "no markers"}</span>`}</div>
      ${n.children.length ? `<span class="fold${shut ? " shut" : ""}" title="${shut ? "Expand" : "Collapse"}">${shut ? "+" + count(n.children) : MINUS_ICON}</span>` : ""}${pr.length ? '<span class="flag"></span>' : ""}${stateTags(n.name)}${addKnob("a subtype of " + n.name)}`;
    el.onclick = (e) => { e.stopPropagation(); const st = e.target.closest(".stag"); if (st) { startState(+st.dataset.si); return; }
      if (e.target.closest(".nadd")) { addMode(n.uid); return; }
      if (e.target.closest(".fold")) { S.collapsed.has(n.uid) ? S.collapsed.delete(n.uid) : S.collapsed.add(n.uid); refresh(true); return; }
      if (e.shiftKey || e.metaKey || e.ctrlKey) { toggleMulti(n.uid); return; }
      select(n.uid); };
    el.onpointerdown = (e) => { if (e.shiftKey || e.metaKey || e.ctrlKey) return; treeDragStart(e, n.uid, el); };
    el.oncontextmenu = (e) => { e.preventDefault(); e.stopPropagation(); const a = pointAnchor(e.clientX, e.clientY);
      if (multiSize() > 1 && S.multi.has(n.uid)) multiMenu(a); else rowMenu(a, n.uid); };
  });
  void $("world").offsetWidth;   // arriving nodes are laid out where they start, so the move to their place below is animated
  sel.style("left", (d) => pos[d.data.uid].x + "px").style("top", (d) => pos[d.data.uid].y + "px");
  sel.each(function () { fitRule(this.querySelector(".rl")); });
  d3.select($("edges")).selectAll("path:not(.leaving)").data(root.links(), (l) => l.target.data.uid).join(
    (enter) => enter.append("path").attr("d", (l) => stub(first ? pos[l.source.data.uid] : from(l.target))),
    (update) => update,
    (exit) => exit.classed("leaving", true).transition().duration(T).ease(easeStd).style("opacity", 0)
      .attr("d", (l) => { const t = into(l.target); return t ? stub(t) : null; }).remove())
    .attr("class", (l) => (l.target.data.draft ? "d" : l.target.data.ghost ? "g" : onPath.has(l.target.data.uid) ? "path" : ""))
    .transition().duration(T).delay((l) => (first ? ARRIVE_LEAD + l.target.depth * 45 : 0)).ease(easeStd)
    .attr("d", (l) => curve(pos[l.source.data.uid], pos[l.target.data.uid]));
  if (pos.draft && !prev.draft && !first) setTimeout(() => { if (lastPos === pos && $("canvas")) ensureVisible(pos.draft); }, panned ? T + 40 : 0);
  else if (!panned && !first && S.sel && pos[S.sel]) ensureVisible(pos[S.sel]);
}
/* the chosen node (and the suggestions beneath it) in view, clear of the composer */
function ensureVisible(p) {
  const c = $("canvas"); if (c.hidden || !c.clientWidth) return;
  const tr = d3.zoomTransform(c), W = c.clientWidth, H = c.clientHeight;
  const top = 56, left = 16, right = W - 56, bottom = H - ($("composer").offsetHeight + 36);
  const x0 = tr.applyX(p.x), x1 = tr.applyX(p.x + NODE_W), y0 = tr.applyY(p.y), y1 = tr.applyY(p.y + NODE_H);
  let dx = 0, dy = 0;
  if (x0 < left) dx = left - x0; else if (x1 > right) dx = right - x1;
  if (y1 > bottom) dy = bottom - y1; if (y0 + dy < top) dy = top - y0;
  if (dx || dy) canvasSel.transition().duration(dur(340)).ease(easeStd).call(zoom.translateBy, dx / tr.k, dy / tr.k);
}
/* fit the tree once the sheet's canvas has its size: laid out at once, but a frame with no size yet fitted the tree to
   nothing (off the canvas). Gives up after `tries` frames, or when that sheet has gone. */
function fitWhenSized(sheet, tries) {
  requestAnimationFrame(() => {
    if (!sheet || SHEET !== sheet || sheet.closing) return;
    const c = $("canvas");
    if (c && c.isConnected && c.clientWidth && c.clientHeight) fit(false);
    else if (tries > 0) fitWhenSized(sheet, tries - 1);
  });
}
function fit(animate = true) {
  const b = Object.values(lastPos); if (!b.length) { canvasSel.call(zoom.transform, d3.zoomIdentity.translate(40, 80)); return; }
  const x0 = Math.min(...b.map((p) => p.x)), x1 = Math.max(...b.map((p) => p.x)) + NODE_W, y0 = Math.min(...b.map((p) => p.y)), y1 = Math.max(...b.map((p) => p.y)) + NODE_H;
  const kl = keyOpen ? 316 : 0;   // an open key keeps its strip on the left, high or low
  const W = $("canvas").clientWidth - kl, H = $("canvas").clientHeight - 220;
  const k = Math.max(0.3, Math.min(1.1, (W - 80) / (x1 - x0), (H - 20) / (y1 - y0)));
  const t = d3.zoomIdentity.translate(kl + (W - (x1 - x0) * k) / 2 - x0 * k, 52 + (H - (y1 - y0) * k) / 2 - y0 * k).scale(k);
  (animate ? canvasSel.transition().duration(dur(360)).ease(easeStd) : canvasSel).call(zoom.transform, t);
}
/* drag a node onto another to move it under that one (onto All cells: to the top level). A press stays a click until it
   travels 5px; Esc cancels; the nodes then glide to their new places like any other change. */
let TD = null;
function treeDragStart(e, u, el) {
  if (e.button !== 0 || e.target.closest(".fold, .stag, .nadd")) return;
  TD = { u, el, x: e.clientX, y: e.clientY, on: false, over: null };
  const clear = () => document.querySelectorAll("#ctb-world .node.drop-t").forEach((x) => x.classList.remove("drop-t"));
  const mv = (ev) => {
    if (!TD) return;
    if (!TD.on) {
      if (Math.hypot(ev.clientX - TD.x, ev.clientY - TD.y) < 5) return;
      TD.on = true; closePop(); tipEl.hidden = true; el.classList.add("dragging"); document.body.style.cursor = "grabbing";
      TD.g = document.createElement("div"); TD.g.className = "drag-ghost"; TD.g.style.top = "0px";
      TD.g.innerHTML = `<span>${esc(find(u).n.name)}</span><span class="to"></span>`; LAYER().appendChild(TD.g);
    }
    TD.g.style.transform = `translate(${ev.clientX + 14}px, ${ev.clientY + 12}px)`;
    const hit = document.elementFromPoint(ev.clientX, ev.clientY), nd = hit && hit.closest("#ctb-world .node:not(.ghost):not(.leaving)");
    const t = nd ? nd.dataset.u : null, over = t && t !== u && (t === "root" || !isUnder(t, u)) ? t : null;
    if (over !== TD.over) { clear(); if (over) nd.classList.add("drop-t"); TD.over = over;
      TD.g.querySelector(".to").innerHTML = !over ? "" : over === "root" ? "→ <b>top level</b>" : `→ into <b>${esc(find(over).n.name)}</b>`; }
  };
  const end = (cancel) => {
    document.removeEventListener("pointermove", mv); document.removeEventListener("pointerup", up); document.removeEventListener("keydown", kd, true);
    const t = TD; TD = null; if (!t || !t.on) return;
    t.g.remove(); clear(); t.el.classList.remove("dragging"); document.body.style.cursor = ""; suppressClick();
    if (cancel || !t.over) return;
    const h = find(t.u), cur = h && h.p ? h.p.uid : "root"; if (h && cur !== t.over) move(t.u, t.over === "root" ? null : t.over);
  };
  const up = () => end(false), kd = (ev) => { if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); end(true); } };
  document.addEventListener("pointermove", mv); document.addEventListener("pointerup", up); document.addEventListener("keydown", kd, true);
}

/* ---- several cell types at once (owner 2026-12-17): Shift-, Ctrl- or Cmd-click adds a node to the selection or takes it out,
   Shift-drag on the canvas draws a box around nodes; Delete or Backspace, or the right-click menu, deletes them. A node whose
   ancestor is selected goes with it; subtypes not selected are asked about (deleted too, or kept and moved up). ---- */
function multiSize() { return S.multi ? S.multi.size : 0; }
function toggleMulti(u) {
  const m = new Set(S.multi || []);
  if (!m.size && S.sel && S.sel !== u) m.add(S.sel);
  m.has(u) ? m.delete(u) : m.add(u);
  setMulti(m);
}
function setMulti(set) {
  const m = new Set([...set].filter((u) => u && u !== "root" && find(u)));
  if (m.size === 1) { const u = [...m][0]; S.multi = new Set(); select(u); return; }   // one left: simply the selected node
  const was = multiSize();
  S.multi = m; S.sel = null; C.target = null; C.mode = "add"; C.draft = "";
  if (m.size > 1 && was < 2) toast(`${m.size} cell types selected · Delete removes them, Esc clears`);
  refresh(true); renderComposer();
  const c = $("canvas"); if (c && c.focus) c.focus({ preventScroll: true });   // Delete reaches the selection, not the composer
}
function clearMulti() { if (!multiSize()) return false; S.multi = new Set(); refresh(true); return true; }
/* the selected nodes no selected ancestor covers, and the subtypes under them not selected themselves */
function multiParts() {
  const m = S.multi || new Set(), roots = [];
  walk(S.model.types, (n) => { if (m.has(n.uid) && !pathOf(n.uid).slice(0, -1).some((a) => m.has(a.uid))) roots.push(n); });
  let below = 0; walk(roots.flatMap((n) => n.children), (n) => { if (!m.has(n.uid)) below += 1; });
  return { roots, below, all: m.size };
}
function multiMenu(a) {
  const k = multiSize();
  menuPop(a, [["mdel", `Delete ${k} cell types`, 1, "del"], null, ["mclear", "Clear the selection", 0, "x"]], (x) => (x === "mdel" ? askDeleteMany(a) : clearMulti()));
}
function askDeleteMany(a) {
  const { roots, below, all } = multiParts(); if (!roots.length) return;
  if (!below) { doDeleteMany(false); return; }
  const anchor = a || nodeAnchor(roots[0].uid);
  menuPop(anchor, [["all", `Delete ${all} cell types and their ${below} other subtype${below === 1 ? "" : "s"}`, 1, "del"],
    ["keep", `Delete ${all} cell types; their other subtypes move up`, 0, "fold"]], (x) => doDeleteMany(x === "keep"));
}
function doDeleteMany(keep) {
  const m = new Set(S.multi || []); if (!m.size) return;
  commit();
  const before = count(S.model.types);
  // a node selected goes; its children go with it, or (keep) take its place, each pruned the same way
  const prune = (list) => list.flatMap((n) => { if (m.has(n.uid)) return keep ? prune(n.children) : []; n.children = prune(n.children); return [n]; });
  const next = prune(S.model.types); S.model.types.splice(0, S.model.types.length, ...next);
  const gone = before - count(S.model.types);
  S.multi = new Set(); toast(`Deleted ${gone} cell type${gone === 1 ? "" : "s"} · ⌘Z undoes`); select(null);
}
function nodeAnchor(u) { const el = document.querySelector(`#ctb-world .node[data-u="${CSS.escape(u)}"]`); if (!el) return pointAnchor(innerWidth / 2, innerHeight / 2); const r = el.getBoundingClientRect(); return pointAnchor(r.left + r.width / 2, r.bottom); }
/* Shift-drag on the canvas: a box; the nodes it touches join the selection */
function bandStart(e) {
  if (!e.shiftKey || e.button !== 0 || S.view !== "tree" || e.target.closest(".node, button, .keyb, .zoombar, #ctb-states, #ctb-key")) return;
  e.preventDefault(); e.stopPropagation(); closePop();
  const c = $("canvas"), r0 = c.getBoundingClientRect(), x0 = e.clientX, y0 = e.clientY;
  const band = document.createElement("div"); band.className = "ctb-band"; c.appendChild(band);
  const base = new Set(S.multi && S.multi.size ? S.multi : S.sel ? [S.sel] : []);
  let hits = new Set(), moved = false;
  const nodes = [...document.querySelectorAll("#ctb-world .node:not(.ghost):not(.leaving):not(.root)")];
  const mv = (ev) => {
    const x1 = Math.min(x0, ev.clientX), y1 = Math.min(y0, ev.clientY), x2 = Math.max(x0, ev.clientX), y2 = Math.max(y0, ev.clientY);
    if (!moved && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 4) return; moved = true;
    Object.assign(band.style, { left: x1 - r0.left + "px", top: y1 - r0.top + "px", width: x2 - x1 + "px", height: y2 - y1 + "px" });
    hits = new Set();
    nodes.forEach((el) => { const r = el.getBoundingClientRect(); const on = r.right > x1 && r.left < x2 && r.bottom > y1 && r.top < y2;
      if (on) hits.add(el.dataset.u); el.classList.toggle("msel", on || base.has(el.dataset.u)); });
  };
  const up = () => {
    document.removeEventListener("pointermove", mv); document.removeEventListener("pointerup", up); band.remove();
    if (!moved) return; suppressClick();
    setMulti(new Set([...base, ...hits]));
  };
  document.addEventListener("pointermove", mv); document.addEventListener("pointerup", up);
}

/* ---- outline ---- */
let dragU = null, OLQ = "";
const OL_G = 28, OL_COL = 300;   // indent per level · width of the tree column, so every rule starts at the same x
const SVG = (d, sw = 1.4) => `<svg class="icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="${sw}" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
const OLI = {
  tpl: SVG('<rect x="2.5" y="2.5" width="11" height="3.2" rx=".8"/><rect x="2.5" y="8.2" width="4.6" height="5.3" rx=".8"/><rect x="9.6" y="8.2" width="3.9" height="5.3" rx=".8"/>'),
  tplSave: SVG('<path d="M4.2 2.5h7.6v11L8 10.8l-3.8 2.7z"/>'),
  edit: SVG('<path d="M10.5 2.8l2.7 2.7L6 12.7H3.3V10z"/>'), dup: SVG('<rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/><path d="M10.5 5.5V4a1.5 1.5 0 0 0-1.5-1.5H4A1.5 1.5 0 0 0 2.5 4v5A1.5 1.5 0 0 0 4 10.5h1.5"/>'),
  del: SVG('<path d="M2.8 4.2h10.4M6.2 4.2V2.8h3.6v1.4M4.2 4.2l.6 9h6.4l.6-9M6.8 6.8v4M9.2 6.8v4"/>'), plus: SVG('<path d="M8 3.2v9.6M3.2 8h9.6"/>', 1.6),
  more: '<svg class="icon" viewBox="0 0 16 16" fill="currentColor"><circle cx="3.4" cy="8" r="1.3"/><circle cx="8" cy="8" r="1.3"/><circle cx="12.6" cy="8" r="1.3"/></svg>',
  search: SVG('<circle cx="7" cy="7" r="4.6"/><path d="m10.4 10.4 3.3 3.3"/>', 1.5), layers: SVG('<path d="M8 2.2 1.8 5.4 8 8.6l6.2-3.2z"/><path d="m1.8 8.2 6.2 3.2 6.2-3.2M1.8 11 8 14.2l6.2-3.2"/>', 1.3),
  expand: SVG('<path d="m4.5 6 3.5-3.5L11.5 6M4.5 10l3.5 3.5 3.5-3.5"/>', 1.5), collapse: SVG('<path d="m4.5 2.5 3.5 3.5 3.5-3.5M4.5 13.5l3.5-3.5 3.5 3.5"/>', 1.5),
  tag: SVG('<path d="M2.5 8.6V3a.5.5 0 0 1 .5-.5h5.6l5 5a1 1 0 0 1 0 1.4l-4.2 4.2a1 1 0 0 1-1.4 0z"/><circle cx="5.6" cy="5.6" r="1"/>'),
  state: SVG('<circle cx="8" cy="8" r="5.3"/><circle cx="8" cy="8" r="1.8"/>'),
  sub: SVG('<path d="M4 2.8v5.4a2 2 0 0 0 2 2h7"/><path d="m10.4 7.6 2.6 2.6-2.6 2.6"/>'),
  fold: SVG('<path d="m4.5 6 3.5-3.5L11.5 6M4.5 10l3.5 3.5 3.5-3.5"/>'),
  upload: SVG('<path d="M8 10V2.5M4.8 5.7 8 2.5l3.2 3.2M3 13.5h10"/>', 1.5),
  book: SVG('<path d="M3 3.2c0-.6.5-1 1-1h8v9.6H4a1 1 0 0 0-1 1z"/><path d="M3 12.8a1 1 0 0 0 1 1h8v-2"/>'),
  x: SVG('<path d="M4.5 4.5l7 7M11.5 4.5l-7 7"/>', 1.6),
};
function drawOutline() {
  const q = fold(OLQ.trim());
  let vis = null;   // searching shows the hits with their lineage, opened
  if (q) { vis = new Set(); walk(S.model.types, (n) => { if (fold(n.name).includes(q) || fold(effRule(n) || "").includes(q)) pathOf(n.uid).forEach((x) => vis.add(x.uid)); }); }
  const shown = (n) => !vis || vis.has(n.uid), open = (n) => !!q || !S.collapsed.has(n.uid);
  const L = (lvl) => (lvl - 1) * OL_G + 30;   // x of the line that runs under a level's parent dot
  const rowHTML = (n, d, last, cont) => {
    const sel = S.sel === n.uid, kids = n.children.filter(shown).length, shut = kids && !open(n);
    const r = effRule(n) || "", pr = problemsOf(n, find(n.uid).p);
    let g = "";
    for (let j = 1; j < d; j++) if (cont[j]) g += `<i class="olln" style="left:${L(j)}px"></i>`;
    if (d) g += `<i class="olel${last ? "" : " cont"}" style="left:${L(d)}px;width:${kids ? 3 : OL_G - 5}px"></i>`;
    if (kids && !shut) g += `<i class="oldn" style="left:${d * OL_G + 30}px;top:calc(50% + ${d ? 5 : 6}px)"></i>`;
    const c = count(n.children);
    return `<div class="olr d${d ? 1 : 0}${sel ? " sel" : ""}" draggable="true" data-u="${n.uid}" style="padding-left:${d * OL_G}px;--ind:${d * OL_G + 26}px" title="${pr.length ? esc(pr.map((p) => p.m).join("\n")) : ""}">${g}
      <span class="olt" style="width:${OL_COL - d * OL_G}px"><span class="car">${kids ? `<button class="olc${shut ? " shut" : ""}" aria-label="${shut ? "Expand" : "Collapse"} ${esc(n.name)}"><svg viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5"><path d="m2 4 3 3 3-3"/></svg></button>` : ""}</span>
        <span class="oldot"></span><span class="nm">${esc(n.name)}</span>${shut ? `<span class="olh">${c} subtype${c > 1 ? "s" : ""}</span>` : ""}</span>
      <span class="rl${n.rule ? "" : " muted-rule"}">${r ? tokensHTML(r) : ""}${stateTags(n.name, true)}</span>${pr.length ? `<span class="pdot" style="background:${pr.some((p) => p.lvl === "bad") ? "var(--fail)" : "var(--warn-dot)"}"></span>` : ""}
      <span class="ola">${sel ? `<button class="olib" data-a="edit" title="Edit">${OLI.edit}</button><button class="olib" data-a="dup" title="Duplicate">${OLI.dup}</button><button class="olib dang" data-a="del" title="Delete">${OLI.del}</button>` : ""}<button class="olm" data-a="more" aria-label="More for ${esc(n.name)}">${OLI.more}</button></span></div>`;
  };
  const groups = S.model.types.filter(shown).map((t) => {
    const out = [], rec = (n, d, last, cont) => { out.push(rowHTML(n, d, last, cont)); const ks = n.children.filter(shown); if (ks.length && open(n)) ks.forEach((x, i) => rec(x, d + 1, i === ks.length - 1, [...cont, !last])); };
    rec(t, 0, true, []); return `<div class="olg" data-g="${t.uid}">${out.join("")}</div>`;
  }).join("");
  const nT = count(S.model.types), parents = []; walk(S.model.types, (n) => { if (n.children.length) parents.push(n.uid); });
  // FLIP: where every row stood before, so after the redraw each glides from there (expand, collapse, move, delete, undo)
  const box = $("outline"), flip = !RM.matches && box.dataset.drawn === "1" && drawOutline.q === OLQ;
  const before = {}, beforeG = {}; let beforeH = 0;
  if (flip) { const o = box.querySelector(".ol"); beforeH = o ? o.offsetHeight : 0;
    box.querySelectorAll(".olr").forEach((r) => { before[r.dataset.u] = r.getBoundingClientRect().top; });
    box.querySelectorAll(".olg").forEach((g) => { beforeG[g.dataset.g] = g.getBoundingClientRect().top; }); }
  drawOutline.q = OLQ; box.dataset.drawn = "1";
  box.innerHTML = `<div class="olw">
    <div class="ol-head"><h3>Cell types</h3><span class="cnt">${nT}</span>
      <label class="ol-search">${OLI.search}<input type="text" id="ctb-olQ" placeholder="Search cell types or markers" value="${esc(OLQ)}" autocomplete="off" spellcheck="false" aria-label="Search cell types or markers"></label>
      <button class="btn" id="ctb-olAdd">${OLI.plus}Add${CHEV(true)}</button></div>
    <div class="ol-states" id="ctb-olStates"></div>
    <div class="ol">
      <div class="ol-band${!S.sel ? " sel" : ""}" id="ctb-olTop">${OLI.layers.replace('class="icon" ', "")}<b>All cells</b><span class="cnt">${nT}</span>${stateTags(null, true)}<span class="sp"></span>
        ${parents.length ? `<span class="olbtns"><button id="ctb-olExp">${OLI.expand}Expand all</button><button id="ctb-olCol">${OLI.collapse}Collapse all</button></span>` : ""}</div>
      ${groups || `<div class="ol-empty">${q ? "No cell types match" : "No cell types yet · add one below"}</div>`}
    </div></div>`;
  fitRules(box);
  if (flip && Object.keys(before).length) flipOutline(box, before, beforeG, beforeH);
  const ol = $("outline"), qi = $("olQ");
  qi.oninput = () => { OLQ = qi.value; const at = qi.selectionStart; drawOutline(); drawStates(); const q2 = $("olQ"); q2.focus(); q2.setSelectionRange(at, at); };
  qi.onkeydown = (e) => { if (e.key === "Escape" && OLQ) { e.stopPropagation(); OLQ = ""; drawOutline(); drawStates(); $("olQ").focus(); } };
  $("olAdd").onclick = (e) => { const a = e.currentTarget; togglePop(a, () => addMenu(a)); };
  ol.querySelectorAll(".olr").forEach((el) => {
    const u = el.dataset.u;
    el.onclick = (e) => {
      const st = e.target.closest(".stag"); if (st) { startState(+st.dataset.si); return; }
      if (e.target.closest(".olc")) { S.collapsed.has(u) ? S.collapsed.delete(u) : S.collapsed.add(u); refresh(true); return; }
      const b = e.target.closest("[data-a]");
      if (b) { if (b.dataset.a === "more") togglePop(b, () => rowMenu(b, u)); else rowAct(u, b.dataset.a); return; }
      select(u); };
    el.oncontextmenu = (e) => { e.preventDefault(); rowMenu(pointAnchor(e.clientX, e.clientY), u); };
    el.ondragstart = (e) => { dragU = u; e.dataTransfer.effectAllowed = "move"; closePop();
      const g = document.createElement("div"); g.className = "drag-ghost"; g.innerHTML = `<span>${esc(find(u).n.name)}</span>`; LAYER().appendChild(g);
      e.dataTransfer.setDragImage(g, 14, 15); setTimeout(() => { g.remove(); el.classList.add("dragging"); }, 0); };
    el.ondragend = () => { el.classList.remove("dragging"); clearDrops(); dragU = null; };
    el.ondragover = (e) => { if (!dragU || dragU === u || isUnder(u, dragU)) return; e.preventDefault(); const z = dropZone(e, el); if (el._z !== z) { clearDrops(); el.classList.add("drop-" + z); el._z = z; } };
    el.ondragleave = (e) => { if (!el.contains(e.relatedTarget)) { el.classList.remove("drop-in", "drop-before", "drop-after"); el._z = null; } };
    el.ondrop = (e) => { e.preventDefault(); const z = dropZone(e, el); clearDrops(); if (!dragU) return; if (z === "in") move(dragU, u); else moveBeside(dragU, u, z); };
  });
  const top = $("olTop");
  top.onclick = (e) => { const st = e.target.closest(".stag"); if (st) { startState(+st.dataset.si); return; }
    if (e.target.closest("#ctb-olExp")) { S.collapsed.clear(); refresh(true); return; }
    if (e.target.closest("#ctb-olCol")) { parents.forEach((u) => S.collapsed.add(u)); refresh(true); return; }
    select(null); };
  top.oncontextmenu = (e) => { e.preventDefault(); addMenu(pointAnchor(e.clientX, e.clientY)); };
  top.ondragover = (e) => { if (dragU) { e.preventDefault(); top.classList.add("drop"); } };
  top.ondragleave = (e) => { if (!top.contains(e.relatedTarget)) top.classList.remove("drop"); };
  top.ondrop = (e) => { e.preventDefault(); clearDrops(); move(dragU, null); };
}
/* the redraw is instant; this plays it back as motion: groups and rows slide from where they were, the list's frame
   resizes, and rows that were not there before drop in, a few ms apart */
function flipOutline(box, before, beforeG, beforeH) {
  const ol = box.querySelector(".ol"), rows = [...box.querySelectorAll(".olr")], grps = [...box.querySelectorAll(".olg")];
  const gTop = new Map(grps.map((g) => [g, g.getBoundingClientRect().top])), rTop = new Map(rows.map((r) => [r, r.getBoundingClientRect().top]));
  const afterH = ol.offsetHeight, o = { duration: 260, easing: EASE };
  if (beforeH && Math.abs(beforeH - afterH) > 1) anim(ol, [{ height: beforeH + "px" }, { height: afterH + "px" }], o);
  const gdy = new Map();
  grps.forEach((g) => { const b = beforeG[g.dataset.g], dy = b == null ? 0 : b - gTop.get(g); gdy.set(g, dy); if (Math.abs(dy) > .5) anim(g, [{ transform: `translateY(${dy}px)` }, { transform: "none" }], o); });
  let k = 0;
  rows.forEach((r) => { const b = before[r.dataset.u];
    if (b == null) { r.classList.add("enter"); r.style.animationDelay = Math.min(k++, 10) * 16 + "ms"; return; }
    const dy = b - rTop.get(r) - (gdy.get(r.parentElement) || 0); if (Math.abs(dy) > .5) anim(r, [{ transform: `translateY(${dy}px)` }, { transform: "none" }], o); });
}
/* a drop lands before a row (top third), after it (bottom third) or into it (the middle) */
const dropZone = (e, el) => { const r = el.getBoundingClientRect(), f = (e.clientY - r.top) / r.height; return f < .3 ? "before" : f > .7 ? "after" : "in"; };
function clearDrops() { document.querySelectorAll(".olr.drop-in, .olr.drop-before, .olr.drop-after, .ol-band.drop").forEach((x) => { x.classList.remove("drop-in", "drop-before", "drop-after", "drop"); x._z = null; }); }
function menuPop(a, items, act) {
  openPop(a, items.map((x) => x ? `<div class="opt${x[2] ? " dang" : ""}" data-a="${x[0]}">${x[3] ? OLI[x[3]] : ""}<span>${x[1]}</span></div>` : '<div class="sepl"></div>').join(""), (d) => {
    d.classList.add("menu"); d.onclick = (e) => { const o = e.target.closest(".opt"); if (!o) return; closePop(); act(o.dataset.a); }; });
}
function rowMenu(a, u) {
  const n = find(u).n;
  menuPop(a, [["sub", "Add subtype", 0, "sub"], ["sib", "Add sibling", 0, "plus"], ["dup", "Duplicate", 0, "dup"], n.children.length ? ["fold", S.collapsed.has(u) ? "Expand" : "Collapse", 0, "fold"] : null, null, ["del", "Delete", 1, "del"]].filter((x, i) => x || i === 4), (x) => rowAct(u, x));
}
function addMenu(a) {
  menuPop(a, [["top", "Cell type", 0, "plus"], S.sel ? ["sub", `Subtype of ${esc(find(S.sel).n.name)}`, 0, "sub"] : null, ["state", "State", 0, "state"], null, ["up", "Upload a workflow", 0, "upload"]].filter((x, i) => x || i === 3),
    (x) => (x === "top" ? select(null) : x === "sub" ? rowAct(S.sel, "sub") : x === "state" ? startState(null) : $("fileIn").click()));
}
function addMode(parentUid) { S.sel = parentUid; C.target = parentUid; C.mode = "add"; C.draft = ""; C.at = true; S.multi = new Set(); refresh(true); $("cIn").focus(); }
function rowAct(u, a) {
  const h = find(u); if (!h) return;
  if (a === "sub") addMode(u);
  else if (a === "sib") addMode(h.p ? h.p.uid : null);
  else if (a === "fold") { S.collapsed.has(u) ? S.collapsed.delete(u) : S.collapsed.add(u); refresh(true); }
  else if (a === "edit") { if (S.sel !== u) select(u); else { const t = $("cIn"); t.focus(); t.setSelectionRange(t.value.length, t.value.length); } }
  else if (a === "dup") {
    commit(); const cp = (x) => ({ uid: uid(), name: x.name, rule: x.rule, children: x.children.map(cp) }), c = cp(h.n);
    c.name = h.n.name + " copy"; c.rule = effRule(h.n);   // the copy is its own type, with the markers it had
    const list = siblingsOf(h.p); list.splice(list.indexOf(h.n) + 1, 0, c); toast(`Duplicated ${h.n.name}`); select(c.uid);
  }
  else if (a === "del") { if (S.sel !== u) select(u); askDelete(); }
}
function isUnder(u, anc) { return pathOf(u).some((n) => n.uid === anc); }
function move(u, to) {
  if (!u) return; const h = find(u); if (!h) return; commit();
  const list = siblingsOf(h.p); list.splice(list.indexOf(h.n), 1); addUnder(to, h.n); dragU = null;
  toast(`${h.n.name} moved${to ? " under " + find(to).n.name : " to top level"}${h.n.children.length ? ` · ${count(h.n.children)} subtypes moved` : ""}`);
  refresh(true);
}
/* reorder: the dragged type becomes the row's sibling, just before or after it */
function moveBeside(u, ref, where) {
  if (!u || u === ref) return; const h = find(u), r = find(ref); if (!h || !r || isUnder(ref, u)) return; commit();
  const from = siblingsOf(h.p); from.splice(from.indexOf(h.n), 1);
  const to = siblingsOf(r.p); to.splice(to.indexOf(r.n) + (where === "after" ? 1 : 0), 0, h.n); dragU = null;
  toast(`${h.n.name} moved ${where} ${r.n.name}`); refresh(true);
}

/* ---- states ---- */
function startState(i) {
  S.sel = null; C.target = null; C.stateEdit = i;
  C.draft = i == null ? "" : stateLine(S.model.states[i]);
  refresh(true); C.mode = "state"; renderComposer(); drawStates(); const t = $("cIn"); t.focus(); t.setSelectionRange(t.value.length, t.value.length);
}
/* the states a node carries ("any" states sit on All cells), as small tags */
function statesOn(name) { return S.model.states.map((s, i) => [s, i]).filter(([s]) => (name == null ? !s.on.length : s.on.some((o) => fold(o) === fold(name)))); }
const addKnob = (what) => `<button class="nadd" title="Add ${esc(what)}" aria-label="Add ${esc(what)}">${PLUS_ICON}</button>`;
const PARENT_TAG = '<span class="ptag">Parent</span>';   // on the box right above the chosen one
function stateTags(name, inline) {
  const sts = statesOn(name); if (!sts.length) return "";
  return `<span class="stags${inline ? " inline" : ""}">${sts.map(([s, i]) => `<span class="stag" data-si="${i}" title="${esc(s.name)}: ${esc(s.rule)}${s.on.length ? "" : " · any cell type"}">${esc(s.name)}</span>`).join("")}</span>`;
}
function drawStates() {
  const box = S.view === "outline" && $("olStates") ? $("olStates") : $("states");   // the outline keeps them in its column
  (box === $("states") ? $("olStates") : $("states"))?.replaceChildren();
  if (box !== $("states") && !S.model.states.length) { box.replaceChildren(); return; }   // the outline adds states from its Add menu
  // a state that was just made pops in once; the rest stay still when the strip is redrawn
  box.innerHTML = S.model.states.map((s, i) => `<span class="st${C.stateEdit === i && C.mode === "state" ? " cur" : ""}${S.newState === i ? " born" : ""}" data-i="${i}" title="Edit ${esc(s.name)}"><b>${esc(s.name)}</b>${tokensHTML(s.rule)}<span class="on">on ${esc(s.on.length ? s.on.join(", ") : "any")}</span><button class="stx" data-x="${i}" aria-label="Remove ${esc(s.name)}">${OLI.x}</button></span>`).join("")
    + `<button class="st add" id="ctb-addState">${OLI.state}State</button>`;
  S.newState = null;
  $("addState").onclick = () => startState(null);
  box.querySelectorAll(".st[data-i]").forEach((el) => el.onclick = (e) => {
    if (e.target.closest(".stx")) { const i = +e.target.closest(".stx").dataset.x; commit(); const s = S.model.states.splice(i, 1)[0]; toast(`Removed ${s.name}`); select(null); return; }
    startState(+el.dataset.i);
  });
}
/* cell types a state usually sits on, from its markers (stand-in for the knowledge base's state records) */
const STATE_HOME = { PD1: ["CD8 T cell", "CD4 T cell", "T cell"], TIM3: ["CD8 T cell", "T cell"], LAG3: ["CD8 T cell", "T cell"], TIGIT: ["CD8 T cell", "T cell"],
  CTLA4: ["Treg", "CD4 T cell"], GZMB: ["CD8 T cell"], TCF1: ["CD8 T cell", "CD4 T cell"], CD103: ["CD8 T cell"], PDL1: ["Melanocytic cell", "Macrophage", "Dendritic cells"] };
const allTypeNames = () => { const out = []; walk(S.model.types, (x) => out.push(x.name)); return out; };
function stateTypeSuggest(rule) {
  const names = allTypeNames(), out = [];
  posCh(rule).forEach((ch) => (STATE_HOME[ch] || []).forEach((n) => { if (names.includes(n) && !out.includes(n)) out.push(n); }));
  return out;
}
/* A state as the composer holds it: `Name: markers on Type, Type`. `colon` and `onAt` (where the cell types start) are
   -1 when not written yet; `on` is null with no "on" (any cell type). */
function splitState(v) {
  const colon = v.indexOf(":");
  if (colon < 0) return { name: v.trim(), rule: null, on: null, colon, onAt: -1, ruleEnd: v.length };
  const rest = v.slice(colon + 1), m = rest.match(/\s+on(\s+|$)/i);
  if (!m) return { name: v.slice(0, colon).trim(), rule: rest.trim() || null, on: null, colon, onAt: -1, ruleEnd: v.length };
  const ruleEnd = colon + 1 + m.index, onAt = ruleEnd + m[0].length;
  return { name: v.slice(0, colon).trim(), rule: rest.slice(0, m.index).trim() || null, on: v.slice(onAt), colon, onAt, ruleEnd };
}
const stateLine = (x) => `${x.name}: ${x.rule}${x.on.length ? " on " + x.on.join(", ") : ""}`;
/* the cell types after "on": the workflow's own names, and what names none ("any" is every cell type) */
function onList(on) {
  const all = allTypeNames(), names = [], unknown = [];
  (on || "").split(",").map((x) => x.trim()).filter((x) => x && !/^any( cell types?)?$/i.test(x)).forEach((x) => {
    const n = all.find((y) => fold(y) === fold(x)); if (n) { if (!names.includes(n)) names.push(n); } else unknown.push(x); });
  return { names, unknown };
}
/* the composer's line set from outside (a suggestion, a cell type picked): caret at the end, the new part glowing */
function setStateLine(text, from) {
  const t = $("cIn"); t.value = text; C.draft = text; C.acHi = 0; C.flash = from != null && from < text.length ? [from, text.length] : null;
  renderComposer(); t.focus(); t.setSelectionRange(text.length, text.length);
}
/* a cell type picked for the state being written: into the line, in place of a name half typed */
function addStateType(n) {
  const v = $("cIn").value, st = splitState(v);
  if (st.onAt < 0) { setStateLine(`${v.replace(/\s+$/, "")} on ${n}`, v.replace(/\s+$/, "").length + 4); return; }
  const parts = st.on.split(","), last = parts.pop().trim(), keep = parts.map((x) => x.trim()).filter(Boolean);
  if (last && allTypeNames().some((y) => fold(y) === fold(last))) keep.push(last);
  const head = v.slice(0, st.onAt), before = (head + keep.join(", ")).length + (keep.length ? 2 : 0);
  setStateLine(head + [...keep, n].join(", "), before);
}
function finishState() {
  commit(); const s = { ...C.stateDraft, on: C.picked.slice() };
  if (C.stateEdit != null) S.model.states[C.stateEdit] = s; else { S.model.states.push(s); S.newState = S.model.states.length - 1; }
  toast(`${s.name} on ${s.on.length ? s.on.join(", ") : "any cell type"}`); C.picked = []; C.stateEdit = null; select(null);
}

/* ---- sidebar ---- */
function renderSide() { if ($("side").classList.contains("open")) drawSettings($("sBody")); }

/* ---- templates ---- */
/* Trees kept under a name for any notebook (server: phenostep.library). Found by name, used with a click, deleted
   after a second click on the row itself. `box` is the open popover. */
const TPL = { saved: [], q: "", ask: null, of: null, box: null };
async function readTemplates() {
  const L = CUR, a = await call(L, "library");
  TPL.of = L; TPL.saved = a.saved || [];
}
function drawTemplates(back) {   // back: the template whose Delete was cancelled, given the focus again
  const list = TPL.box.querySelector(".lib"), L = TPL.of, q = TPL.q.trim().toLowerCase();
  TPL.box.querySelector(".lib-find").hidden = !TPL.saved.length;
  const rows = TPL.saved.filter((x) => x.name.toLowerCase().includes(q));
  list.innerHTML = rows.length ? rows.map((x, i) => (TPL.ask === x.name
    ? `<div class="lrow ask" data-i="${i}" role="group" aria-label="Delete ${esc(x.name)}?"><span class="ln" title="${esc(x.name)}">Delete ${esc(x.name)}?</span><button class="btn ghost" data-a="no">Cancel</button><button class="btn dang" data-a="yes">Delete</button></div>`
    : `<div class="lrow" data-i="${i}"><button class="lopen" data-a="open"><span class="ln" title="${esc(x.name)}">${esc(x.name)}</span><span class="d">${x.types} type${x.types === 1 ? "" : "s"}</span></button><button class="ibtn" data-a="ask" title="Delete" aria-label="Delete ${esc(x.name)}">${OLI.del}</button></div>`)).join("")
    : `<p class="ctb-note">${TPL.saved.length ? "No match" : "No templates yet"}</p>`;
  const focus = (sel) => { const b = list.querySelector(sel); if (b) b.focus(); };
  if (back) focus(`.lrow[data-i="${rows.findIndex((x) => x.name === back)}"] [data-a="ask"]`);
  list.querySelectorAll("[data-a]").forEach((b) => b.onclick = async (e) => {
    e.stopPropagation();   // the row is drawn again under the pointer: not a click outside
    const x = rows[+b.closest(".lrow").dataset.i], a = b.dataset.a;
    if (a === "ask") { TPL.ask = x.name; drawTemplates(); focus('[data-a="no"]'); return; }
    if (a === "no") { TPL.ask = null; drawTemplates(x.name); return; }
    b.disabled = true;
    try {
      use(L);
      if (a === "open") { const found = await call(L, "read", { name: x.name }); closePop(); use(L); applyFound(found, x.name); return; }
      TPL.saved = (await call(L, "library", { name: x.name }, "DELETE")).saved || [];
      TPL.ask = null; drawTemplates(); offerTemplates(); toast(`Deleted ${x.name}`);
    } catch (err) { b.disabled = false; toast(err.message); }
  });
}
function templatesPop(anchor) {
  TPL.q = ""; TPL.ask = null;
  openPop(anchor, `<div class="tpl"><div class="tpl-h"><h4>Use a template</h4><button class="lnk" data-f>Import a file</button></div>
    <label class="ol-search lib-find" hidden>${OLI.search}<input type="text" placeholder="Search templates" autocomplete="off" spellcheck="false" aria-label="Search templates"></label>
    <div class="lib"><p class="ctb-note"><span class="sm-spin"></span>Reading…</p></div></div>`, (d) => {
    TPL.box = d; const q = d.querySelector("input");
    d.querySelector("[data-f]").onclick = () => { closePop(); $("fileIn").click(); };
    q.oninput = () => { TPL.q = q.value; TPL.ask = null; drawTemplates(); };
    readTemplates().then(() => { if (popEl !== d) return; drawTemplates(); placePop(d, anchor); if (TPL.saved.length) q.focus({ preventScroll: true }); },
      (err) => { if (popEl === d) d.querySelector(".lib").innerHTML = `<p class="ctb-note bad">${esc(err.message)}</p>`; });
  });
}
function saveTemplatePop(anchor) {
  openPop(anchor, `<div class="tpl"><h4>Save as template</h4>
    <div class="lib-save"><input type="text" placeholder="Name" aria-label="Template name" autocomplete="off" spellcheck="false"><button class="btn primary" disabled>Save</button></div></div>`, (d) => {
    const L = CUR, f = d.querySelector("input"), b = d.querySelector(".btn");
    const taken = () => TPL.saved.some((x) => x.name.toLowerCase() === f.value.trim().toLowerCase());
    // a name already in use: the button says what it will do
    const say = () => { b.disabled = !f.value.trim(); b.textContent = taken() ? "Replace" : "Save"; };
    f.oninput = say;
    f.onkeydown = (e) => { if (e.key === "Enter" && !b.disabled) { e.preventDefault(); b.click(); } };
    b.onclick = async () => {
      const name = f.value.trim(), overwrite = taken(); b.disabled = true;
      try { use(L); TPL.saved = (await call(L, "library", { params: paramsOf(), name, overwrite })).saved || []; closePop(); toast(`Saved ${name} as a template`); }
      catch (err) { say(); toast(err.message); }
    };
    readTemplates().then(() => { if (popEl === d) say(); }, () => { /* saving says what is wrong */ });
    f.focus({ preventScroll: true });
  });
}
/* where a Custom tree starts: a template is offered once there is one */
function offerTemplates() { $("chTpl").hidden = !TPL.saved.length; }
/* The channels Automatic reads (the server's `reads`, the run's own check) with no gate in at least one image:
   SCIMAP Pro would gate them by GMM, so the step asks first (server: tools.ungated_refusal). */
function ungatedReads() {
  return READS.filter((ch) => S.match[ch] !== "not" && GATES[ch] && GATES[ch].missing.length);
}
function ungatedNote(open) {
  if (!open.length) return "";
  const n = open.length, names = open.slice(0, 5).map(esc).join(", ") + (n > 5 ? ` and ${n - 5} more` : "");
  const some = open.filter((ch) => GATES[ch] && GATES[ch].gated.length);
  const where = some.length ? ` <span class="ug-some">${some.length === n ? "Gated in some images only." : `${some.length} gated in some images only.`}</span>` : "";
  if (S.ungated === "gmm") {
    return `<div class="ctb-ungated ok"><p><b>GMM gates</b> for ${names}. The result names them.</p>
      <button class="lnk" id="ctb-ugUndo">Set gates instead</button></div>`;
  }
  // No gate set by hand: GMM gates are the ready answer (owner 2026-12-11), the first button; after a Gate step
  // the note says they are the same automatic gates it set.
  const gmmTip = "SCIMAP Pro fits a gate for each by GMM (Gaussian mixture)";
  return `<div class="ctb-ungated"><p><b>No manual gate for ${n} marker${n === 1 ? "" : "s"}</b>: ${names}.${where}
    ${GATE_STEP ? "Use the GMM gates set automatically, as in the Gate step?" : "Use GMM gates set automatically?"}</p>
    <div class="row-actions"><button class="btn primary" id="ctb-ugGmm" data-tip="${gmmTip}">Use GMM gates</button>
      <button class="btn" id="ctb-ugSet">Set gates</button></div></div>`;
}
/* gating in the viewer, on this marker: the handoff gating's bridge reads (gatingAgentBridge.js), as the Gate
   step leaves it when it opens the viewer */
async function checkGate(ch) {
  const L = CUR, g = GATES[ch] || { gated: [], missing: [] };
  const project = g.missing[0] || g.gated[0] || ((L.ctx.nb && L.ctx.nb.context && L.ctx.nb.context.projects) || [])[0];
  try { sessionStorage.setItem("plexora:gating-handoff", JSON.stringify({ project, marker: ch, at: Date.now() })); } catch (e) { /* it opens on its own marker */ }
  save();
  if (SHEET) SHEET.close({ instant: true, leaving: true });
  if (WS.flush) await WS.flush();
  WS.lastProject = project; WS.openViewer({ tool: "gating" });
}
function textOf() {
  const lines = []; if (S.tissue) lines.push(`@tissue ${S.tissue.toLowerCase()}`); if (S.disease) lines.push(`@disease ${S.disease.toLowerCase()}`); if (S.species) lines.push(`@species ${S.species.toLowerCase()}`);
  if (!S.settings.kb) lines.push("@knowledge base none");
  walk(S.model.types, (n, p, d) => lines.push("    ".repeat(d) + n.name + (n.rule ? ": " + n.rule : "")));
  if (S.model.states.length) { lines.push("", "states:"); S.model.states.forEach((s) => lines.push(`    ${s.name}: ${s.rule} on ${s.on.length ? s.on.join(", ") : "any"}`)); }
  return lines.join("\n");
}

/* ================= composer ================= */
const C = { mode: "add", target: null, draft: "", at: false, picked: [], pendingRule: null, stateDraft: null };
function select(u) {
  S.multi = new Set();
  S.sel = u; C.target = u; C.mode = u ? "edit" : "add"; C.draft = ""; C.at = false;
  if (u) { const n = find(u).n, r = effRule(n); C.draft = `${n.name}: ${r || ""}`; }   // its conditions, ready to edit or add to
  refresh(true); renderComposer(); const t = $("cIn"); t.focus(); t.setSelectionRange(t.value.length, t.value.length);
}
function renderComposer() {
  const tgt = C.target ? find(C.target) : null, n = tgt && tgt.n, name = n && n.name;
  const key = C.mode + "|" + C.target;
  if (key !== C.key) { C.key = key; C.tried = false; C.acHi = 0;   // rows ease in when the composer switches to something else
    const cp = $("composer"); cp.classList.remove("swap"); void cp.offsetWidth; if (!RM.matches) cp.classList.add("swap"); }
  // one header row: what is being written (bold), where it sits (muted), what it inherits (right)
  let q = "", ph = "", chips = [], crumb = "", inhH = "", icon = OLI.tag;
  // where it sits: the way down from All cells, the parent last, in the blue of its box in the tree and never cut short
  const crumbsOf = (u, incl) => { const w = ["All cells", ...(u ? pathOf(u) : []).slice(0, incl ? undefined : -1).map((x) => x.name)].map(esc), par = w.pop();
    return `<span class="c-un">under</span>${w.length ? `<span class="c-up">${w.join('<span class="cs">›</span>')}<span class="cs">›</span></span>` : ""}<span class="c-par">${par}</span>`; };
  if (n && ["edit", "markers", "next", "confirmDelete"].includes(C.mode)) {
    crumb = crumbsOf(n.uid, false); const inh = inherited(n.uid);
    if (inh.length && C.mode !== "confirmDelete") inhH = `inherits ${inh.map(tokensHTML).join('<span class="tk-semi">·</span>')}`;
  }
  // chips come in three kinds: a suggestion (an outlined pill: something to write), a command (a quiet button: something
  // to do) and an exit (a quiet button pushed to the right: done, cancel, delete)
  switch (C.mode) {
    case "add":
      icon = OLI.plus; crumb = crumbsOf(n && n.uid, true);
      q = n || S.model.types.length ? "New cell type" : "First cell type";
      ph = "Name, or Name: CD3e+, CD8a−";
      chips = suggestChildren(C.target).slice(0, 5).map((x) => ({ t: x, a: () => submit(x) }));
      if (n) chips.push({ t: "Done", kind: "end", a: () => select(null) });
      break;
    case "name":
      icon = OLI.plus; crumb = crumbsOf(C.addParent, true);
      q = `Name for ${tokensHTML(C.pendingRule)}?`; ph = "Name";
      chips = namesFor(C.pendingRule).map((x) => ({ t: x, a: () => submit(x) }));
      break;
    case "markers": {
      q = `Markers for ${esc(name)}?`; ph = "CD3e+, CD8a−";
      const k = kbFor(name);
      chips = suggestMarkers(n).map((r) => ({ t: r, s: k && k.rule === r ? "knowledge base" : "", a: () => submit(r) }));
      if (k) chips.unshift({ t: "Knowledge base", ic: "book", a: () => submit("") });
      break; }
    case "next":
      icon = OLI.plus; q = "New cell type"; ph = "Name, or Name: CD3e+, CD8a−";   // beside the one just added, under the same parent
      chips = [{ t: `Under ${name} instead`, ic: "sub", kind: "cmd", a: () => { C.mode = "add"; renderComposer(); $("cIn").focus(); } },
        { t: "Done", kind: "end", a: () => select(null) }];
      break;
    case "edit":
      q = esc(name); ph = "Name: markers";
      chips = [{ t: "Add subtype", ic: "sub", kind: "cmd", a: () => { C.mode = "add"; C.draft = ""; renderComposer(); $("cIn").focus(); } },
        { t: "Add sibling", ic: "plus", kind: "cmd", a: () => { const p = find(C.target).p; addMode(p ? p.uid : null); } },
        { t: "Delete", ic: "del", kind: "end", cls: "dang", a: () => askDelete() }];
      break;
    case "confirmDelete": {
      const c = count(n.children);
      q = `Delete ${esc(name)} and ${c} subtype${c > 1 ? "s" : ""}?`; ph = "";
      chips = [{ t: "Delete all", cls: "solid-dang", a: () => doDelete(true) }, { t: "Keep subtypes", a: () => doDelete(false) }, { t: "Cancel", kind: "end", a: () => select(C.target) }];
      break; }
    case "state": {
      icon = OLI.state; ph = "Proliferating: Ki67+ on CD8 T cell";
      const st = splitState(C.draft); C.statePhase = st.onAt >= 0;
      crumb = st.onAt >= 0 && st.name ? `States › ${esc(st.name)}` : `States · ${S.model.states.length || "no"} state${S.model.states.length === 1 ? "" : "s"}`;
      if (st.onAt < 0) {
        q = "State and its markers?";
        // a suggestion fills the line up to "on", and the slot after it shows where the cell types go
        chips = STATE_SUGGEST.filter((x) => !S.model.states.some((y) => x.startsWith(y.name + ":"))).map((x) => ({ t: x, a: () => setStateLine(x + " on ", 0) }));
      } else {
        q = `${esc(st.name)} on which cell types?`;
        const listed = onList(st.on).names;
        chips = stateTypeSuggest(st.rule).filter((x) => !listed.includes(x)).slice(0, 5).map((x) => ({ t: x, a: () => addStateType(x) }));
        chips.push({ t: "Any cell type", kind: "cmd", a: () => setStateLine(C.draft.slice(0, st.ruleEnd)) });
        chips.push({ t: "Done", kind: "end", a: () => submit() });
      }
      chips.push({ t: "Cancel", kind: "end", a: () => select(null) });
      break; }
  }
  // nothing to suggest: what you can do next
  if (!chips.length) chips = [{ t: "Add a state", ic: "state", kind: "cmd", a: () => startState(null) }, { t: "Upload a workflow", ic: "upload", kind: "cmd", a: () => $("fileIn").click() }];
  // every row keeps its height, so the composer never resizes as things come and go
  $("cHead").innerHTML = `<span class="c-ic${icon === OLI.state ? " vi" : ""}">${icon}</span><b class="c-t">${q}</b>${crumb ? `<span class="c-cr">${crumb}</span>` : ""}${inhH ? `<span class="inh muted-rule">${inhH}</span>` : ""}`;
  $("cX").hidden = !(C.target || C.at || C.mode !== "add");
  // templates are of the whole tree: offered while no one cell type is being edited
  $("cTpl").hidden = !$("cX").hidden; $("composer").classList.toggle("tpls", !$("cTpl").hidden);
  $("bTplSave").disabled = !S.model.types.length;
  const t = $("cIn"); t.placeholder = ph; t.disabled = C.mode === "confirmDelete";
  if (t.value !== C.draft) t.value = C.draft; autosize();
  const label = (c) => (c.t.includes("+") || c.t.includes("−") ? (c.t.includes(":") ? `${esc(c.t.split(":")[0])}: ${tokensHTML(c.t.split(":").slice(1).join(":"))}` : tokensHTML(c.t)) : esc(c.t));
  $("cChips").innerHTML = ""; chips.forEach((c) => {
    const b = document.createElement("button"), kind = c.kind || "sug";
    b.className = "chip" + (kind !== "sug" ? " cmd" : "") + (kind === "end" ? " end" : "") + (c.cls ? " " + c.cls : "");
    b.innerHTML = (c.ic ? OLI[c.ic] : "") + label(c) + (c.x ? `<span class="x">${OLI.x}</span>` : "") + (c.s ? `<span class="s">${esc(c.s)}</span>` : "");
    b.onclick = c.a; $("cChips").appendChild(b); });
  C.chips = chips; preview(); drawSyntax();
}
function autosize() { const t = $("cIn"); if (!t.value.includes("\n")) { t.style.height = ""; return; } t.style.height = "auto"; t.style.height = Math.min(140, t.scrollHeight) + "px"; }   // grows only for a pasted branch
const normRule = (r) => (r || "").replace(/\s+/g, "").replace(/−/g, "-");
function sameAsKB(name, rule) { const k = name && kbFor(name); return !!(k && k.rule && rule && normRule(rule) === normRule(k.rule)); }
function splitLine(s) { const i = s.indexOf(":"); return i < 0 ? [s.trim(), null] : [s.slice(0, i).trim(), s.slice(i + 1).trim()]; }
function looksLikeRule(s) { const ts = lex(s); return ts.length && ts.filter((x) => x.k === "m").length && ts.every((x) => x.k !== "m" || x.role); }
/* ---- autocomplete: panel markers (and names) as you type, most relevant first ---- */
let KBCLS = null;
function canonOf(ch) { const r = MATCH_ROWS.find((x) => x.ch === ch); return !r ? ch : r.st === "matched" ? r.to : isMatched(ch) ? S.match[ch] : ch; }
function classOf(ch) { if (!KBCLS) { KBCLS = {}; KB_MARKERS.forEach(([c, , cl]) => { KBCLS[normName(c)] = cl; }); } return KBCLS[normName(canonOf(ch))] || ""; }
const posCh = (r) => (r ? lex(r).filter((t) => t.k === "m" && t.role === "pos" && t.r.ok).map((t) => t.r.channel) : []);
function acContext() {
  const t = $("cIn"), v = t.value, pos = t.selectionStart ?? v.length, tgt = C.target ? find(C.target) : null;
  const c = { v, pos, before: v.slice(0, pos), ruleStart: 0, inName: false, name: null, state: C.mode === "state", inh: [], parentUid: C.target };
  if (C.mode === "markers") { c.name = tgt && tgt.n.name; c.inh = tgt ? inherited(tgt.n.uid) : []; c.parentUid = tgt && tgt.p ? tgt.p.uid : null; }
  else if (["add", "next", "edit", "state"].includes(C.mode)) {
    const ci = v.indexOf(":");
    if (ci < 0 || pos <= ci) c.inName = true; else { c.ruleStart = ci + 1; c.name = v.slice(0, ci).trim(); }
    if (C.mode === "edit") { c.inh = tgt ? inherited(tgt.n.uid) : []; c.parentUid = tgt && tgt.p ? tgt.p.uid : null; }
    else if (C.mode === "next") { c.parentUid = tgt && tgt.p ? tgt.p.uid : null; c.inh = tgt && tgt.p ? [...inherited(tgt.p.uid), effRule(tgt.p)].filter(Boolean) : []; }
    else if (tgt) c.inh = [...inherited(tgt.n.uid), effRule(tgt.n)].filter(Boolean);
  } else return null;
  return c;
}
function markerPills(part, c) {
  const typed = new Set(lex(c.v.slice(c.ruleStart)).filter((t) => t.k === "m" && t.r.ok && t.role).map((t) => t.r.channel));
  const inh = new Set(c.inh.flatMap(posCh)), out = [], seen = new Set();
  const add = (ch, why, ctx) => { if (!PANEL.includes(ch) || seen.has(ch) || typed.has(ch)) return; seen.add(ch); out.push({ ch, why, ctx }); };
  const k = c.name && kbFor(c.name);
  if (c.state) PANEL.filter((ch) => classOf(ch) === "state").forEach((ch) => add(ch, "state marker", true));
  if (k) posCh(k.rule).forEach((ch) => add(ch, k.name, true));
  const desc = (kk) => kk.children.flatMap((cn) => { const kc = kbFor(cn); return kc ? [kc, ...desc(kc)] : []; });   // whole subtree, nearest first
  if (k) desc(k).forEach((kc) => posCh(kc.rule).forEach((ch) => add(ch, "subtype: " + kc.name, true)));
  if (c.name) for (const [re, ms] of NAME_HINTS) if (re.test(c.name)) ms.forEach((x) => add(x.replace(/(\+|-|±)$/, ""), "", true));
  const pu = c.parentUid && find(c.parentUid), pk = pu && kbFor(pu.n.name);
  (pk ? pk.children : KB_TREE.map((n) => n.name)).forEach((cn) => { const kc = kbFor(cn); if (kc) posCh(kc.rule).forEach((ch) => add(ch, kc.name, false)); });
  PANEL.filter((ch) => classOf(ch) === "lineage").forEach((ch) => add(ch, "", false));
  PANEL.forEach((ch) => add(ch, "", false));
  const q = normName(part); let list;
  if (q) { const m = (x, f) => f(normName(x.ch)) || f(normName(canonOf(x.ch)));
    const pre = out.filter((x) => m(x, (s) => s.startsWith(q))); list = [...pre, ...out.filter((x) => !pre.includes(x) && m(x, (s) => s.includes(q)))]; }
  else list = out.filter((x) => !inh.has(x.ch));
  return list.slice(0, 8);
}
function autocomplete() {
  if (C.mode === "state") {   // after "on": the cell types of the workflow
    const t = $("cIn"), v = t.value, pos = t.selectionStart ?? v.length, st = splitState(v);
    if (st.onAt >= 0 && pos >= st.onAt) {
      const comma = v.lastIndexOf(",", pos - 1), from = Math.max(st.onAt, comma + 1), lead = v.slice(from, pos).match(/^\s*/)[0].length;
      const q = fold(v.slice(from, pos)); if (!q) return null;
      const listed = onList(st.on).names, home = stateTypeSuggest(st.rule);
      const names = allTypeNames().filter((n) => !listed.includes(n) && (fold(n).startsWith(q) || fold(n).split(" ").some((w) => w.startsWith(q)))).slice(0, 6);
      return { kind: "type", start: from + lead, items: names.map((n) => ({ insert: n, html: esc(n), ctx: home.includes(n) })) };
    }
  }
  const c = acContext(); if (!c) return null;
  if (c.inName) {
    if (c.state || C.mode === "edit") return null;
    const q = fold(c.before); if (!q) return null;
    const near = suggestChildren(c.parentUid), all = Object.values(KB).filter((k) => kbFor(k.name)).map((k) => k.name);
    const names = [...new Set([...near, ...all])].filter((n) => fold(n) !== q && (fold(n).startsWith(q) || fold(n).split(" ").some((w) => w.startsWith(q)))).slice(0, 6);
    return { kind: "name", start: 0, items: names.map((n) => ({ insert: n, html: esc(n), ctx: near.includes(n) })) };
  }
  const seg = c.before.slice(c.ruleStart); let s = 0; const re = /[,;()\s]/g; let m; while ((m = re.exec(seg))) s = m.index + 1;
  const part = seg.slice(s);
  if (/^(or|and)$/i.test(part) || /(\+\/-|[+\-±?])$/.test(part)) return null;                       // a finished marker or a keyword
  if (!part && seg.trim() && !/[,;(:]\s*$|\b(or|and)\s+$/i.test(c.before)) return null;             // wait for a separator
  return { kind: "marker", start: c.ruleStart + s, part,
    items: markerPills(part, c).map((x) => ({ insert: x.ch + "+", html: esc(x.ch), tip: x.why, ctx: x.ctx })) };
}
function acAccept(i) {
  const ac = C.ac, x = ac && ac.items[i]; if (!x) return;
  const t = $("cIn"), v = t.value, pos = t.selectionStart ?? v.length;
  if (ac.kind === "type") { const rest = v.slice(pos).replace(/^[^,]*/, ""); setStateLine(v.slice(0, ac.start) + x.insert + rest, ac.start); return; }
  if (ac.kind === "name") { const rest = v.slice(pos); t.value = x.insert + rest; C.draft = t.value; C.flash = [0, x.insert.length];
    if (!rest.trim() && (C.mode === "add" || C.mode === "next")) { submit(x.insert); return; } }
  else { t.value = v.slice(0, ac.start) + x.insert + v.slice(pos); const caret = ac.start + x.insert.length; t.setSelectionRange(caret, caret); C.flash = [ac.start, caret]; }   // what was just put in glows once
  t.focus(); C.draft = t.value; C.acHi = 0; autosize(); preview();
}
/* the row under the field says one thing at a time: suggestions while a marker is being typed, else what is wrong,
   else how the rule reads and where it comes from, else a tip. Never the rule again: the field already shows it, coloured. */
function preview() {
  const v = $("cIn").value, p = $("cPrev"); let h = "", err = false;
  renderHL(); C.ac = null; syncDraft();
  $("cGo").classList.toggle("idle", !v.trim()); $("cGo").disabled = C.mode === "confirmDelete";
  if (C.mode === "state" && (splitState(v).onAt >= 0) !== !!C.statePhase) { renderComposer(); return; }   // to the cell types, or back
  if (C.mode !== "confirmDelete" && !v.includes("\n")) {
    const ac = autocomplete();
    if (ac && ac.items.length) {
      const was = !!p.querySelector(".ac");   // fades in when it appears, not on every keystroke
      C.ac = ac; C.acHi = Math.min(C.acHi || 0, ac.items.length - 1);
      p.innerHTML = `<div class="ac${was ? "" : " in"}">${ac.items.map((x, i) => `<button class="acp${i === C.acHi ? " hi" : ""}${x.ctx ? " ctx" : ""}" data-i="${i}"${x.tip ? ` data-tip="${esc(x.tip)}"` : ""}>${x.html}</button>`).join("")}<span class="ac-k">Tab</span></div>`;
      p.querySelectorAll(".acp").forEach((b) => { b.onmousedown = (e) => e.preventDefault(); b.onclick = () => acAccept(+b.dataset.i); });
      $("cField").classList.remove("err"); return;
    }
  }
  if (C.mode === "confirmDelete") { p.innerHTML = '<span class="msg n">Keep subtypes moves them up a level</span>'; $("cField").classList.remove("err"); return; }
  if (C.mode === "state" && v.trim() && !v.includes("\n")) {
    const st = splitState(v), pr = st.rule ? checkRule(st.rule, { state: true }).probs.filter((m) => C.tried || m !== "Needs one positive marker") : [];
    const on = onList(st.on), done = on.unknown.filter((x) => C.tried || !v.trimEnd().endsWith(x));   // a name still being typed is not wrong yet
    const bad = [...pr, ...done.map((x) => `No cell type called “${x}”`)];
    p.innerHTML = bad.length ? bad.map((m) => `<span class="msg">${esc(m)}</span>`).join("")
      : st.rule ? `<span class="reading"><b>${esc(st.name)}</b> ${readRule(st.rule)} · on ${on.names.length ? on.names.map((x) => `<b>${esc(x)}</b>`).join(", ") : "any cell type"}</span>`
      : '<span class="msg n">Write it as Name: markers on a cell type</span>';
    $("cField").classList.toggle("err", bad.length > 0); return;
  }
  if (v.includes("\n")) { const n = parseIndented(v.replace(/\t/g, "    ")); const c = count(n); h = `<span class="msg n">Adds ${c} cell type${c === 1 ? "" : "s"}${C.target ? " under " + esc(find(C.target).n.name) : ""} · ↵ to add, ⇧↵ new line</span>`; }
  else if (v.trim()) {
    let name, rule;
    if (C.mode === "markers") rule = v; else if (C.mode === "name") name = v; else { [name, rule] = splitLine(v); if (rule === null && looksLikeRule(name) && C.mode !== "edit") { rule = name; name = null; } }
    if (rule) { const r = checkRule(rule), probs = r.probs.filter((m) => C.tried || m !== "Needs one positive marker");
      if (probs.length) { err = true; h += probs.map((m) => `<span class="msg">${esc(m)}</span>`).join(""); }
      else if (!r.probs.length) h += `<span class="reading">${readRule(rule)}</span>`;
      if (!name && C.mode !== "markers" && !probs.length) { const nf = namesFor(rule); h += `<span class="msg n">↵ then name it${nf.length ? " · " + esc(nf[0]) + "?" : ""}</span>`; } }
    if (name && C.mode !== "markers") { const k = kbFor(name), u = unresolvable(name);
      if (k && !rule) h += `<span class="msg n">Knowledge base</span><span class="reading">${k.rule ? readRule(k.rule) : "through its subtypes"}</span>`;
      else if (k && rule && sameAsKB(name, rule) && !err) h += '<span class="src">Knowledge base definition</span>';
      else if (k && rule && !err) h += `<span class="src w">Replaces the knowledge base's ${esc(k.name)}</span>`;
      else if (u && !rule) h += `<span class="msg w">${esc(u)}</span>`;
      else if (!rule && !u && C.mode !== "edit") h += `<span class="msg n">New cell type · markers next</span>`; }
  }
  $("cField").classList.toggle("err", err);
  if (!h && !v.trim()) h = `<span class="tip-rot" id="ctb-tipRot">${TIPS[tipI % TIPS.length]}</span>`;   // nothing to show: a rotating tip
  p.innerHTML = h;
}
/* a refused Enter: the field gives a small shake instead of a dialog */
function nudge() { const c = $("composer"); c.classList.remove("nudge"); void c.offsetWidth; if (!RM.matches) c.classList.add("nudge"); }
const TIPS = ['Try <code>CD4 T cell: CD4+, CD8a-</code>', "Click any cell type to edit it", "Type a name and its markers follow",
  "Paste an indented list to add a whole branch", "<b>Tab</b> takes the first suggestion", 'Use <code>±</code> to lift a parent\'s marker'];
let tipI = 0;
function submit(text) {
  const v = (text != null ? text : $("cIn").value).replace(/\s+$/, "");
  if (C.mode === "add" || C.mode === "next") {
    if (!v.trim()) return;
    // After a type is added the next one typed is its sibling; "Add subtype" goes a level down
    // (2026-12-22: every next type was nested under the one just added).
    const at = C.mode === "next" && C.target ? find(C.target) : null;
    const parent = at ? (at.p ? at.p.uid : null) : C.target;
    if (v.includes("\n")) { commit(); const br = parseIndented(v.replace(/\t/g, "    ")); const conv = (x) => ({ uid: uid(), name: x.name, rule: x.rule, children: x.children.map(conv) });
      br.map(conv).forEach((x) => addUnder(parent, x)); toast(`Added ${count(br)} cell types`); C.draft = ""; select(parent); return; }
    let [name, rule] = splitLine(v);
    if (rule === null && looksLikeRule(name)) { C.pendingRule = name; C.mode = "name"; C.draft = ""; C.addParent = parent; renderComposer(); return; }
    if (rule && checkRule(rule).probs.length) { C.tried = true; preview(); nudge(); return; }
    const k = kbFor(name); if (k && fold(k.name) === fold(name)) name = k.name;
    commit(); C.at = false; const nn = newNode(name, rule); addUnder(parent, nn); S.sel = nn.uid; C.target = nn.uid; C.draft = "";
    C.mode = rule ? "next" : "markers"; refresh(true); $("cIn").focus(); return;
  }
  if (C.mode === "name") {
    if (!v.trim()) return; let name = v.trim(); const k = kbFor(name); if (k) name = k.name;
    commit(); C.at = false; const nn = newNode(name, C.pendingRule); addUnder(C.addParent, nn); S.sel = nn.uid; C.target = nn.uid; C.draft = ""; C.mode = "next"; C.pendingRule = null; refresh(true); return;
  }
  if (C.mode === "markers") { const n = find(C.target).n; if (v.trim() && checkRule(v).probs.length) { C.tried = true; preview(); nudge(); return; } if (v.trim()) { commit(); n.rule = v.trim(); } C.draft = ""; C.mode = "next"; refresh(true); $("cIn").focus(); return; }
  if (C.mode === "edit") { if (!v.trim()) return; const n = find(C.target).n; const [name, rule] = splitLine(v); if (rule && checkRule(rule).probs.length) { C.tried = true; preview(); nudge(); return; }
    const k = kbFor(name), same = sameAsKB(name, rule);
    commit(); n.name = name; n.rule = rule && (!same || n.rule) ? rule : null; C.draft = `${n.name}: ${effRule(n) || ""}`; refresh(true); toast("Saved"); return; }
  if (C.mode === "state") {   // `Name: markers on Type, Type`; no "on" is any cell type
    const st = splitState(v); if (!st.name || !st.rule) { toast("Write it as Name: markers on a cell type"); nudge(); return; }
    const on = onList(st.on);
    if (checkRule(st.rule, { state: true }).probs.length || on.unknown.length) { C.tried = true; preview(); nudge(); return; }
    C.stateDraft = { name: st.name, rule: st.rule }; C.picked = on.names; finishState(); return; }
}
function askDelete() { const n = find(C.target).n; if (n.children.length) { C.mode = "confirmDelete"; renderComposer(); } else doDelete(true); }
function doDelete(all) {
  const h = find(C.target);
  const go = () => { commit(); const list = siblingsOf(h.p); const i = list.indexOf(h.n);
    list.splice(i, 1, ...(all ? [] : h.n.children)); toast(`Deleted ${h.n.name}${all && h.n.children.length ? " and " + count(h.n.children) + " subtypes" : ""}`); select(null); };
  // in the outline the rows going away fade out first (in the tree, nodes leave by themselves); the rest then slide up
  const gone = []; if (all) walk([h.n], (x) => gone.push(x.uid)); else gone.push(h.n.uid);
  const rows = S.view === "outline" && !RM.matches ? gone.map((u) => document.querySelector(`.olr[data-u="${u}"]`)).filter(Boolean) : [];
  if (rows.length) { rows.forEach((r) => r.classList.add("leaving")); setTimeout(go, 130); } else go();
}


/* ================= the builder's DOM, made once ================= */
const BUILDER_HTML = `<div id="ctb-builder" role="dialog" aria-modal="true" aria-labelledby="bTitle" hidden>
  <div class="bar">
    <div class="b-title"><span class="b-tile"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><rect x="5.5" y="1.8" width="5" height="3.4" rx=".8"/><rect x="1.5" y="10.8" width="5" height="3.4" rx=".8"/><rect x="9.5" y="10.8" width="5" height="3.4" rx=".8"/><path d="M8 5.2v2.6M4 10.8V7.8h8v3"/></svg></span>
      <span><b id="ctb-bTitle">Cell types</b><small id="ctb-bSub"></small></span></div>
    <span class="vsep"></span>
    <button class="ctx" id="ctb-bCtx" title="Tissue, disease and species"></button>
    <div class="seg" id="ctb-bView"><button data-v="tree" class="on"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><rect x="5.5" y="1.8" width="5" height="3.4" rx=".8"/><rect x="1.5" y="10.8" width="5" height="3.4" rx=".8"/><rect x="9.5" y="10.8" width="5" height="3.4" rx=".8"/><path d="M8 5.2v2.6M4 10.8V7.8h8v3"/></svg>Tree</button><button data-v="outline"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"><path d="M2.5 3.5h11M5.5 8h8M5.5 12.5h8M2.5 3.5v9"/></svg>Outline</button></div>
    <span class="sp"></span>
    <span id="ctb-bProbs"></span>
    <span class="grp2">
      <button class="ibtn" id="ctb-bUndo" title="Undo  ⌘Z"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M5 4 2 7l3 3"/><path d="M2 7h7.5a3.5 3.5 0 0 1 0 7H7"/></svg></button>
      <button class="ibtn" id="ctb-bRedo" title="Redo  ⇧⌘Z"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="m11 4 3 3-3 3"/><path d="M14 7H6.5a3.5 3.5 0 0 0 0 7H9"/></svg></button>
    </span>
    <span class="vsep"></span>
    <span class="grp2">
      <button class="ibtn" id="ctb-bDown" title="Download"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2.5v7.5M4.8 7 8 10.2 11.2 7M3 13.5h10"/></svg></button>
      <button class="ibtn" id="ctb-bUp" title="Upload a workflow (.txt or .json)"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 10V2.5M4.8 5.7 8 2.5l3.2 3.2M3 13.5h10"/></svg></button>
    </span>
    <input type="file" id="ctb-fileIn" accept=".txt,.json,.csv" hidden>
    <span class="vsep"></span>
    <button class="ibtn" id="ctb-bSide" title="Settings" aria-label="Settings" aria-expanded="false"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg></button>
    <span class="vsep"></span>
    <button class="btn primary done" id="ctb-bClose" title="Done  Esc">Done</button>
  </div>
  <div class="main">
    <div class="stage">
      <div id="ctb-canvas" tabindex="-1"><div class="grid"></div><div id="ctb-world"><svg id="ctb-edges"></svg></div></div>
      <div id="ctb-outline" hidden></div>
      <div class="states" id="ctb-states"></div>
      <div class="zoombar" id="ctb-zoombar">
        <button class="ibtn" id="ctb-zIn" title="Zoom in"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M8 3.5v9M3.5 8h9"/></svg></button>
        <button class="ibtn" id="ctb-zOut" title="Zoom out"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M3.5 8h9"/></svg></button>
        <i></i>
        <button class="ibtn" id="ctb-zFit" title="Fit"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2.5 6V2.5H6M10 2.5h3.5V6M13.5 10v3.5H10M6 13.5H2.5V10"/></svg></button>
      </div>
      <div class="empty-hint" id="ctb-emptyHint" hidden>No cell types yet</div>
      <div class="keyf" id="ctb-keyf"></div>
      <div class="chooser" id="ctb-chooser" hidden><div class="ch-card" role="dialog" aria-label="Custom cell types">
        <h3>Custom cell types</h3><p>Start from this panel's graph, a template, or nothing.</p>
        <div class="ch-actions"><button class="btn" id="ctb-chEmpty">Start empty</button><button class="btn" id="ctb-chTpl" hidden>Use a template</button><button class="btn primary" id="ctb-chCust">Customize this graph</button></div>
        <div class="ch-alt">or <button class="lnk" id="ctb-chUp">upload a workflow</button></div></div></div>
      <div class="composer" id="ctb-composer">
        <div class="c-head" id="ctb-cHead"></div>
        <div class="c-tools">
          <span class="c-tpl" id="ctb-cTpl"><button class="c-syn" id="ctb-bTpl" aria-haspopup="dialog" aria-label="Use a template">${OLI.tpl}<span>Use a template</span></button><button class="c-syn" id="ctb-bTplSave" aria-haspopup="dialog" aria-label="Save as template">${OLI.tplSave}<span>Save as template</span></button><i></i></span>
          <button class="c-syn" id="ctb-cSyn" aria-expanded="false"><svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><path d="M2 3.5c2-.8 4-.8 6 .6 2-1.4 4-1.4 6-.6v9c-2-.8-4-.8-6 .6-2-1.4-4-1.4-6-.6z"/><path d="M8 4.1v9"/></svg>Syntax</button>
          <button class="c-x" id="ctb-cX" title="Close  Esc" hidden><svg viewBox="0 0 12 12" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M2.5 2.5l7 7M9.5 2.5l-7 7"/></svg></button>
        </div>
        <div class="syn" id="ctb-syn" hidden></div>
        <div class="c-row"><div class="c-field" id="ctb-cField"><div class="c-hl" id="ctb-cHl" aria-hidden="true"></div><textarea id="ctb-cIn" rows="1" spellcheck="false" autocomplete="off" aria-label="Composer"></textarea>
          <button class="c-go" id="ctb-cGo" title="Enter"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M12.5 3.5v4.5a2 2 0 0 1-2 2H3.5"/><path d="M6 7.5 3.5 10 6 12.5"/></svg></button></div></div>
        <div class="c-prev" id="ctb-cPrev"></div>
        <div class="chips" id="ctb-cChips"></div>
      </div>
    </div>
    <aside class="side" id="ctb-side"><div class="side-in">
      <h3 class="side-h">Settings</h3>
      <div class="side-body" id="ctb-sBody"></div>
    </div></aside>
  </div>
</div>

`;
/* ================= once: what every Cell types step shares (tooltips, popovers, the inline graph) ================= */
let inited = false;
// titles become the builder's own tooltips (no system UI anywhere: owner, builder v6-v8)
const TITLES = new MutationObserver((ms) => ms.forEach((m) => { if (m.type === "attributes") untitle(m.target); else m.addedNodes.forEach((n) => { if (n.nodeType === 1) { untitle(n); n.querySelectorAll("[title]").forEach(untitle); } }); }));
function watchTitles(root) {
  if (!root || root._ctbTitles) return; root._ctbTitles = true;
  if (root.hasAttribute && root.hasAttribute("title")) untitle(root);
  root.querySelectorAll("[title]").forEach(untitle);
  TITLES.observe(root, { subtree: true, childList: true, attributes: true, attributeFilter: ["title"] });
}
function init() {
  if (inited) return; inited = true;
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => fitRules());
  addEventListener("resize", () => document.querySelectorAll(".sm-ctb .sg-wrap").forEach((w) => w._fit && w._fit(false)));
  tipEl = document.createElement("div"); tipEl.className = "tip"; tipEl.hidden = true; LAYER().appendChild(tipEl);
  document.addEventListener("pointerover", (e) => {
    const el = e.target.closest && e.target.closest(".sm-ctb [data-tip]"); clearTimeout(tipT);
    if (!el || !el.dataset.tip) { tipEl.hidden = true; return; }
    tipT = setTimeout(() => { tipEl.textContent = el.dataset.tip; tipEl.hidden = false;
      const r = el.getBoundingClientRect(), w = tipEl.offsetWidth, h = tipEl.offsetHeight;
      tipEl.style.left = Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2)) + "px";
      tipEl.style.top = (r.top - h - 6 < 8 ? r.bottom + 6 : r.top - h - 6) + "px"; }, 350);
  });
  document.addEventListener("pointerdown", () => { clearTimeout(tipT); if (tipEl) tipEl.hidden = true; });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && popEl && !e.defaultPrevented) { closePop(); e.stopPropagation(); e._handled = true; } }, true);
  setInterval(() => {
    const el = $("tipRot"); if (!el || document.hidden) return;
    el.classList.add("out");
    setTimeout(() => { const e2 = $("tipRot"); if (!e2) return; tipI++; e2.innerHTML = TIPS[tipI % TIPS.length]; e2.classList.remove("out"); }, 220);
  }, 3800);
  document.addEventListener("keydown", (e) => {
    if (!SHEET) return;
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") { e.preventDefault(); e.shiftKey ? redo() : undo(); }
    // Delete or Backspace deletes the selected cell types, unless the keys are typing in a field
    const t = e.target, typing = t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable);
    if ((e.key === "Delete" || e.key === "Backspace") && !typing && !popEl && !S.choose && !e.metaKey && !e.ctrlKey) {
      if (multiSize() > 1) { e.preventDefault(); askDeleteMany(null); }
      else if (S.sel && find(S.sel)) { e.preventDefault(); rowAct(S.sel, "del"); }
    }
  });
}

/* ================= the builder's DOM, made once and moved into each sheet ================= */
// Between opens its nodes are out of the document, so $() also looks in this index of the ids made here.
const IDX = {};
function build() {
  init();
  if (MAIN) return;
  const t = document.createElement("template"); t.innerHTML = BUILDER_HTML.trim();
  const proto = t.content.firstElementChild, bar = proto.querySelector(".bar");
  proto.querySelectorAll("[id^='ctb-']").forEach((el) => { IDX[el.id.slice(4)] = el; });
  const tree = bar.querySelector(".b-tile svg").cloneNode(true); tree.setAttribute("width", "16"); tree.setAttribute("height", "16");
  bar.querySelector(".b-title").remove();
  MAIN = proto.querySelector(".main");
  HEAD = [...bar.children];
  TITLE = window.ScimapSheet.title(tree, "Cell types", "");
  [MAIN, ...HEAD].forEach(watchTitles);
  $("bClose").onclick = closeBuilder;
  $("chCust").onclick = () => leaveChooser(() => { S.choose = false; refresh(); $("cIn").focus(); });
  $("chEmpty").onclick = () => leaveChooser(() => { S.choose = false; openBuilder([]); });
  $("chUp").onclick = () => $("fileIn").click();
  $("chTpl").onclick = (e) => { const a = e.currentTarget; togglePop(a, () => templatesPop(a)); };
  $("bTpl").onclick = (e) => { const a = e.currentTarget; togglePop(a, () => templatesPop(a)); };
  $("bTplSave").onclick = (e) => { const a = e.currentTarget; togglePop(a, () => saveTemplatePop(a)); };
  $("bView").onclick = (e) => {
    const b = e.target.closest("button"); if (!b || b.dataset.v === S.view) return; S.view = b.dataset.v;
    [...$("bView").querySelectorAll("button")].forEach((x) => x.classList.toggle("on", x === b)); placeThumb($("bView"));
    refresh(); anim(S.view === "tree" ? $("canvas") : $("outline"), [{ opacity: 0 }, { opacity: 1 }], { duration: 220, easing: EASE_OUT });
    if (S.view === "tree") requestAnimationFrame(() => fit(false));
  };
  $("bUndo").onclick = undo; $("bRedo").onclick = redo;
  $("bDown").onclick = (e) => { const a = e.currentTarget; togglePop(a, () => openPop(a, `<h4>Download</h4><div class="optlist" style="margin-top:0">
    <div class="opt" data-f="txt">Workflow text<span class="sub">.txt</span></div><div class="opt" data-f="json">Tree<span class="sub">.json</span></div>
    <div class="opt" data-f="png">Picture of the graph<span class="sub">.png</span></div></div>`, (d) => {
    d.querySelector(".optlist").onclick = (ev) => { const o = ev.target.closest(".opt"); if (!o) return; closePop(); downloadAs(o.dataset.f); }; })); };
  $("bUp").onclick = () => $("fileIn").click();
  $("fileIn").onchange = (e) => { const f = e.target.files[0]; e.target.value = ""; if (f) loadFile(f); };
  MAIN.addEventListener("dragover", (e) => { if ([...e.dataTransfer.types].includes("Files")) e.preventDefault(); });
  MAIN.addEventListener("drop", (e) => { if (e.dataTransfer.files.length) { e.preventDefault(); loadFile(e.dataTransfer.files[0]); } });
  $("bCtx").onclick = () => { openSide(); $("sBody").scrollTop = 0; $("cT").focus({ preventScroll: true }); };
  $("bSide").onclick = () => ($("side").classList.contains("open") ? closeSide() : openSide());

  STAGE = MAIN.querySelector(".stage");
  new ResizeObserver(() => { placeKey(); if (synOpen) drawSyntax(); if (S.view === "outline") fitRules($("outline")); }).observe(STAGE);

  $("cSyn").onmousedown = (e) => e.preventDefault();
  $("cSyn").onclick = () => setSyn(!synOpen);
  canvasSel = d3.select($("canvas")).call(zoom).on("dblclick.zoom", null);
  $("canvas").addEventListener("click", (e) => { if ((e.target === $("canvas") || e.target === $("world")) && !e.shiftKey) select(null); });
  $("canvas").addEventListener("pointerdown", bandStart);
  // right-click on the canvas: the selection's menu, else what can be added
  $("canvas").addEventListener("contextmenu", (e) => { if (e.target.closest(".node")) return; e.preventDefault();
    const a = pointAnchor(e.clientX, e.clientY); if (multiSize() > 1) multiMenu(a); else addMenu(a); });
  $("zIn").onclick = () => canvasSel.transition().duration(dur(200)).ease(easeStd).call(zoom.scaleBy, 1.25);
  $("zOut").onclick = () => canvasSel.transition().duration(dur(200)).ease(easeStd).call(zoom.scaleBy, 0.8);
  $("zFit").onclick = () => fit();
  $("cIn").addEventListener("input", () => { C.draft = $("cIn").value; C.acHi = 0; autosize(); preview(); });
  $("cIn").addEventListener("click", () => preview());
  $("cIn").addEventListener("keyup", (e) => { if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) preview(); });
  $("cIn").addEventListener("paste", () => setTimeout(() => { C.draft = $("cIn").value; autosize(); preview(); }, 0));
  $("cIn").addEventListener("keydown", (e) => {
    const ac = C.ac && C.ac.items.length ? C.ac : null;
    if (ac && (e.key === "ArrowDown" || e.key === "ArrowUp")) { e.preventDefault(); C.acHi = ((C.acHi || 0) + (e.key === "ArrowDown" ? 1 : ac.items.length - 1)) % ac.items.length; preview(); return; }
    if (ac && e.key === "Tab") { e.preventDefault(); acAccept(C.acHi || 0); return; }
    if (ac && e.key === "Enter" && !e.shiftKey && ac.kind === "marker" && ac.part) { e.preventDefault(); acAccept(C.acHi || 0); return; }
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); }
    else if (e.key === "Tab" && C.chips && C.chips.length && !$("cIn").value.trim()) { e.preventDefault(); C.chips[0].a(); }
    else if (e.key === "Escape") { select(null); }
  });
  $("cGo").onmousedown = (e) => e.preventDefault();   // the caret stays in the field
  $("cGo").onclick = () => { if ($("cGo").classList.contains("idle")) { $("cIn").focus(); return; } submit(); };
  $("cIn").addEventListener("scroll", () => { $("cHl").scrollTop = $("cIn").scrollTop; });
  $("cX").onclick = () => { C.stateEdit = null; select(null); };

}

/* ================= the step: Match markers, then Automatic or Custom, in the notebook's card ================= */
let CUR = null, DATA_OF = null;
/** Make one step the current one: its state, its body, its data. */
function use(L) {
  if (!L) return;
  CUR = L; STEP = L.body;
  WS = (L.ctx && L.ctx.ws) || window.__scimap || WS;
  if (L.S) S = L.S;
  GATED = L.cell && Array.isArray(L.cell.gated) ? new Set(L.cell.gated) : null;
  if (L.data && DATA_OF !== L.data) { setData(L.data); DATA_OF = L.data; }
}
async function call(L, rest, body, method = "POST") {
  const API = window.ScimapApi;
  const url = API.url("/api/notebooks/" + encodeURIComponent(L.ctx.nb.id) + "/celltypes/" + rest);
  const r = await fetch(url, body === undefined ? {} : { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  let a = null; try { a = await r.json(); } catch (err) { a = null; }
  if (!r.ok || !a || a.success === false) {
    const e = new Error((a && (a.message || (a.error && a.error.message))) || "SCIMAP Pro could not read the knowledge base.");
    e.status = r.status; if (a && typeof a.error === "string") e.body = a;   // {error: code, title, message, detail}
    throw e;
  }
  return a;
}
/** The knowledge base's tree for the step's panel and context (SCIMAP Pro), and the panel's marker matches. */
async function loadData(L) {
  const st = L.S || L.values || {};
  const matches = L.S ? L.S.match : (L.values && L.values.matches) || null;
  const fresh = !L.S && !("tissue" in (L.values || {})) && !("disease" in (L.values || {}));
  try {
    const d = await call(L, "tree", { tissue: st.tissue || null, disease: st.disease || null, species: st.species || null, matches, fresh, cell: L.cell && L.cell.id });
    L.data = { panel: d.panel || [], kbText: d.text || "", kbStates: d.kbStates || [], papers: d.papers || {}, match: d.match || [], unresolvable: d.unresolvable, unused: d.unused, reads: d.reads || [],
      kbMarkers: d.kbMarkers || [], sample: d.sample || {}, gates: d.gates || {}, fresh };
    L.error = null;
  } catch (err) { L.error = { message: err.message, status: err.status, body: err.body || {} }; }
  DATA_OF = null;
}
/** What the step stores: everything a rerun and a reload need. */
function paramsOf() {
  const rows = rowsFrom(S.model);
  // While the chooser asks (Customize this graph, or Start empty) nothing is chosen yet: the step keeps the route
  // it had, so a reload or a page drawn again offers Custom and Start empty again (owner 2026-12-17).
  return { engine: "strict", route: S.choose ? S.chooseFrom || null : S.route || null, ungated: S.ungated || null, tissue: S.tissue || null, disease: S.disease || null,
    species: S.species ? S.species.toLowerCase() : null, matches: S.match, matches_ok: !!S.matchOk,
    mode: { Careful: "conservative", Balanced: "balanced", Exploratory: "exploratory" }[S.settings.mode] || "balanced",
    kb_states: S.settings.kbStates !== false, uncertainty: !!S.settings.borderline, kb: S.settings.kb !== false,
    unknown: S.settings.unknown, conflict: S.settings.conflict, likely: S.settings.likely,
    rules: rows.rules, states: rows.states };
}
function save(soon = true, auto = false) {
  const L = CUR; if (!L || !L.ctx || !L.S || L.S !== S) return;
  const p = paramsOf(), key = JSON.stringify(p);
  if (key === L.savedKey) return;
  L.savedKey = key;
  if (L.values) Object.assign(L.values, p);
  L.ctx.setParams(L.cell.id, p, soon, auto);
  checkSoon(L);
}
/* SCIMAP Pro checks the workflow as it would run it (POST /celltypes/check): each problem lands on its cell type */
function checkSoon(L) {
  clearTimeout(L.checkT);
  L.checkT = setTimeout(async () => {
    if (!L.S) return;
    const was = CUR; use(L);
    const p = paramsOf(), uids = [], names = []; walk(S.model.types, (n) => { uids.push(n.uid); names.push(n.name); });
    if (was && was !== L) use(was);
    if (p.route !== "custom" || !p.rules.length) { L.check = null; return; }
    let by = {};
    try {
      const a = await call(L, "check", { params: p });
      if (SHEET && BL === L) told("check");
      const put = (u, x) => { (by[u] = by[u] || []).push(x); };
      // "line 4: Odd T (alternative 2): ..." on the node itself reads "alternative 2: ..."
      const plain = (m, name) => { m = String(m || "").replace(/^line \d+:\s*/, "");
        if (name && m.startsWith(name)) { m = m.slice(name.length).replace(/^\s*\((alternative \d+)\)\s*:/, "$1:").replace(/^:\s*/, ""); }
        return m.charAt(0).toUpperCase() + m.slice(1); };
      (a.problems || []).forEach((x) => put(x.row != null && uids[x.row] ? uids[x.row] : "all",
        { lvl: x.severity === "error" ? "bad" : "warn", m: plain(x.message, x.row != null ? names[x.row] : null) }));
      (a.types || []).forEach((t) => { if (!t.callable && uids[t.row]) put(uids[t.row], { lvl: "warn", m: "A marker it needs is not on this panel: its cells stay at the type above" }); });
    } catch (err) { by = {}; }
    L.check = by;
    const back = CUR; use(L);
    if (SHEET && BL === L) refresh(true); else renderStep();
    if (back && back !== L) use(back);
  }, 400);
}
/* a changed match: SCIMAP Pro reads the tree again with it (a marker matched at last brings its types) */
function reloadSoon(L) {
  clearTimeout(L.reload);
  L.reload = setTimeout(async () => { await loadData(L); use(L); renderStep(); if (SHEET && BL === L) refresh(true); if (BL && BL !== L) use(BL); }, 250);
}
function runStep() { const L = CUR; if (!L) return; save(false); if (L.ctx.run) L.ctx.run(L.cell.id); }

/** The Cell types step's body: one node per step, kept between the notebook's renders. */
function step(cell, ctx, values) {
  init();
  const local = ctx.local(cell.id);
  const L = local.ctb || (local.ctb = { body: document.createElement("div"), S: null, data: null });
  L.body.className = "sm-ctb sm-ctb-step";
  L.cell = cell; L.ctx = ctx; L.values = values;
  watchTitles(L.body);
  if (!L.data && !L.loading) {
    L.loading = true;
    loadData(L).then(() => {
      L.loading = false;
      use(L);
      if (!L.S && L.data) {
        L.S = newState(values); use(L); L.savedKey = JSON.stringify(paramsOf());
        // a new step reads the knowledge base for the tissue gating was given, and keeps it for the run
        const said = L.data.fresh ? L.data.sample || {} : {};
        if (said.tissue || said.disease) { S.tissue = said.tissue || null; S.disease = said.disease || null; save(true, true); }
        checkSoon(L);
      }
      renderStep();
      if (BL && BL !== L) use(BL);
      openOnArrival(L);
    });
  }
  use(L); renderStep();
  if (BL && BL !== L) use(BL);   // the open builder keeps its own step
  return L.body;
}

/** `?open=celltypes`: the page was asked for the builder on this step. Opened once, as the step's own
 *  buttons open it: on the tree already written (Custom), else on the knowledge base's with the choice
 *  of starting from it or empty. */
function openOnArrival(L) {
  const want = window.ScimapOpening;
  if (!want || want.tool !== "celltypes" || want.cell !== L.cell.id || want.done || !L.data) return;
  want.done = true;
  use(L);
  if (S.route === "custom") openBuilder(null, null);
  else { S.chooseFrom = S.route || null; S.choose = true; openBuilder(fromKB(KB_TREE), null); }
}

/** Open the builder on a step from outside its body (the step's menu): no origin, so the sheet rises. */
function open(cell, ctx, origin) {
  const L = ctx.local(cell.id).ctb; if (!L || !L.data) return;
  use(L); openBuilder(S.route === "custom" ? null : fromKB(KB_TREE), origin || null);
}

/* for the browser checks (CDP): the builder's own functions and live state, read with `with (ScimapBuilder.__test())` */
function __test() {
  return { $, select, submit, undo, redo, preview, renderComposer, setSyn, acAccept, startState, finishState, rowAct, moveBeside,
    move, askDelete, doDelete, drawOutline, renderStep, fit, closePop, walk, find, count, loadFile, downloadAs, textOf,
    get S() { return S; }, get C() { return C; }, get TD() { return TD; }, get keyOpen() { return keyOpen; },
    get OLQ() { return OLQ; }, set OLQ(v) { OLQ = v; }, get SHEET() { return SHEET; } };
}

return { step, open, close: closeBuilder, __test };
})();

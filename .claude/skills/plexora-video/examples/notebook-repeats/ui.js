// Shared by every app take of "Several images per patient" (stage_take.sh puts it in front of each take's storyboard):
// the targets in the notebook (Compare groups, Mixed model, Fold change), the HUD, and small helpers. A target is a selector, or a function returning an element or a page point.

// the first VISIBLE element matching a selector, optionally holding some text
const vis = (sel, text) => () => [...document.querySelectorAll(sel)]
  .find((e) => e.offsetParent !== null && e.getBoundingClientRect().width > 0
    && (!text || (text instanceof RegExp ? text.test(e.textContent.trim()) : e.textContent.trim().includes(text))));
let NTHSTEP = -1;   // which step of that name, counted from the end
const step = (title) => () => [...document.querySelectorAll(".sm-cell[data-cell]")].filter((c) => c.querySelector(".sm-cell-title")?.textContent.trim() === title).at(NTHSTEP);
const nth = (n, t) => () => { const k = NTHSTEP; NTHSTEP = n; try { return t(); } finally { NTHSTEP = k; } };   // a target read on another step of the same name
const within = (title, sel, text) => () => { const c = step(title)(); return c && [...c.querySelectorAll(sel)].find((e) => e.offsetParent && (!text || (text instanceof RegExp ? text.test(e.textContent.trim()) : e.textContent.trim().includes(text)))); };
const COMP = "Compare groups", MIX = "Mixed model", FOLD = "Fold change";
let TOOL = COMP, NTH = 0;   // the take's step, and which of its plots a target reads (0 the left one)

const UI = {
  tool: (id) => `[data-guide="tool:${id}"]`,
  main: ".sm-main",
  view: (name) => vis("button, [role=button], [role=radio]", new RegExp("^" + name + "$")),  // a view in the sidebar
  opt: (name) => vis(`.sm-ui-opt[title="${name}"]`),                                        // an open menu's choice
  choice: (name) => vis(".sm-ui-picker .sm-ui-opt-name", new RegExp("^" + name + "$")),           // a line of a several-columns picker
  // a form's row: its label's own element, then a field in it
  row: (title, label) => () => {
    const l = [...step(title)().querySelectorAll(".sm-form-label")].find((e) => e.offsetParent && e.textContent.trim().startsWith(label));
    if (!l) return null;
    const id = "pv-row-" + label.replace(/\W/g, ""); let e = document.getElementById(id);
    if (!e) { e = document.createElement("div"); e.id = id; l.offsetParent.appendChild(e); }
    const q = l.getBoundingClientRect();
    Object.assign(e.style, { position: "absolute", pointerEvents: "none", left: "0px", top: "0px", width: "780px", height: q.height + 4 + "px" });
    const o = e.getBoundingClientRect(); e.style.left = q.left - o.left - 8 + "px"; e.style.top = q.top - o.top - 2 + "px";
    return e;
  },
  number: (title, label) => () => {
    const l = [...step(title)().querySelectorAll(".sm-form-label")].find((e) => e.offsetParent && e.textContent.trim().startsWith(label)), y = l && l.getBoundingClientRect();
    return l && [...step(title)().querySelectorAll("input")].filter((e) => e.offsetParent).find((e) => Math.abs(e.getBoundingClientRect().top + e.getBoundingClientRect().height / 2 - y.top - y.height / 2) < 10);
  },
  // a step's plot, and boxes over it (elements a ring can go round, in the page's own pixels)
  plot: (title) => () => [...(step(title)()?.querySelectorAll(".js-plotly-plot") || [])].filter((e) => e.offsetParent)[NTH],
  over: (g, id, x0, y0, x1, y1) => {
    const p = g.parentElement; let e = document.getElementById(id);
    if (!e) { e = document.createElement("div"); e.id = id; e.style.position = "absolute"; e.style.pointerEvents = "none"; p.appendChild(e); if (getComputedStyle(p).position === "static") p.style.position = "relative"; }
    Object.assign(e.style, { left: g.offsetLeft + x0 + "px", top: g.offsetTop + y0 + "px", width: x1 - x0 + "px", height: y1 - y0 + "px" });
    return e;
  },
  at: (g, axis, name) => { const a = g._fullLayout[axis], c = a._categories?.length ? a._categories : null, k = c || a.ticktext || []; let i = k.indexOf(name); if (i < 0) i = k.findIndex((v) => String(v).startsWith(name)); return a.c2p(c ? i : a.tickvals[i]); },   // named rows, or numbered ones with names beside them
  // a square of a heatmap (row y, column x): a page point, or a box round it
  square: (title, y, x) => () => { const g = UI.plot(title)(), r = g.getBoundingClientRect(), s = g._fullLayout._size; return [r.left + g._fullLayout.xaxis._offset + UI.at(g, "xaxis", x), r.top + g._fullLayout.yaxis._offset + UI.at(g, "yaxis", y)]; },
  box: (title, y, x, pad = 0) => () => { const g = UI.plot(title)(), f = g._fullLayout, s = f._size, w = Math.abs(f.xaxis.c2p(1) - f.xaxis.c2p(0)) / 2, h = Math.abs(f.yaxis.c2p(1) - f.yaxis.c2p(0)) / 2, a = f.xaxis._offset + UI.at(g, "xaxis", x), b = f.yaxis._offset + UI.at(g, "yaxis", y); return UI.over(g, "pv-sq-" + (y + x).replace(/\W/g, ""), a - w - pad, b - h - pad, a + w + pad, b + h + pad); },
  // a whole row of a plot, its name with it
  line: (title, y, right = 1) => () => { const g = UI.plot(title)(), f = g._fullLayout, s = f._size, h = Math.min(24, Math.abs(f.yaxis.c2p(1) - f.yaxis.c2p(0)) / 2), b = f.yaxis._offset + UI.at(g, "yaxis", y); return UI.over(g, "pv-ln-" + y.replace(/\W/g, ""), 4, b - h, s.l + s.w * right + (right === 1 && s.r > 40 ? 64 : 0), b + h); },   // with the row's p beside it
  bar: (title) => () => { const g = UI.plot(title)(), r = g.getBoundingClientRect(), b = [...g.querySelectorAll(".colorbar, .cbbg, .cbfills")].map((e) => e.getBoundingClientRect()).filter((q) => q.width > 4 && q.height > 40)[0]; return b && UI.over(g, "pv-bar", b.left - r.left - 4, b.top - r.top - 4, b.right - r.left + 30, b.bottom - r.top + 4); },
  text: (title, re) => () => [...step(title)().querySelectorAll("*")].filter((e) => e.offsetParent && re.test(e.textContent.trim())).pop(),
  // the page box from one element to another
  span: (id, a, b) => () => {
    const p = a(), q = b(); if (!p || !q) return null; const o = p.closest("table").parentElement, r = o.getBoundingClientRect(), s = p.getBoundingClientRect(), t = q.getBoundingClientRect(); let e = document.getElementById(id);
    if (!e) { e = document.createElement("div"); e.id = id; e.style.position = "absolute"; e.style.pointerEvents = "none"; o.appendChild(e); if (getComputedStyle(o).position === "static") o.style.position = "relative"; }
    Object.assign(e.style, { left: s.left - r.left + "px", top: s.top - r.top + "px", width: t.right - s.left + "px", height: t.bottom - s.top + "px" }); return e;
  },
  chip: (title, i) => () => [...step(title)().querySelectorAll(".sm-emb-pairchip-side")].filter((e) => e.offsetParent)[i],     // From (0) and To (1) over an image
};
const press = (e) => { if (!e) return false; ["pointerdown", "mousedown", "pointerup", "mouseup", "click"].forEach((k) => e.dispatchEvent(new (k[0] === "p" ? PointerEvent : MouseEvent)(k, { bubbles: true, cancelable: true }))); return true; };
// work done unfilmed at the start of a take: each step is tried until it answers true, then the next; for a `wait` cue
const drive = (...steps) => { let i = 0, rest = 0; return () => { if (rest-- > 0) return false; if (i < steps.length) { if (steps[i]()) { i++; rest = 12; } return false; } return true; }; };
const setField = (target) => () => { const e = target(); e.focus(); e.select(); };           // select what a number box holds, before typing over it

// a target read on the right plot instead
const right = (t) => () => { const k = NTH; NTH = 1; try { return t(); } finally { NTH = k; } };

// the HUD: "Several images per patient · <chapter> · k of 7"
const CH = ["", "Count the images", "Count the patients", "Why it matters", "Keep every image", "Which one to use", "One sample against another", "What you can say"];
function hud(k, duration, { from = 0.4 } = {}) {
  return { label: "Several images per patient", from: from - 0.5, to: duration + 5, total: 7, chapters: [[from, CH[k]]], progress: () => k };
}

const ease = (e) => (e < 0.5 ? 4 * e * e * e : 1 - Math.pow(-2 * e + 2, 3) / 2);
// scroll an element as a pure function of time: keys [[t, y]], eased between them; y may be a function returning a
// scrollTop (read once, at its key); dur is one time for all, or one per key after the first; null leaves the page where the app put it
function scrollEl(sel, keys, dur = 0.9) {
  const memo = new Map();
  const at = (i) => { const y = keys[i][1]; if (typeof y !== "function") return y; if (!memo.has(i)) memo.set(i, y()); return memo.get(i); };
  return (s) => {
    const el = document.querySelector(sel);
    if (!el || s < keys[0][0]) return;
    let y = at(0);
    for (let i = 1; i < keys.length; i++) {
      if (s < keys[i][0]) break;
      const from = y, to = at(i);
      y = from + (to - from) * ease(Math.min(1, (s - keys[i][0]) / (Array.isArray(dur) ? dur[i - 1] : dur)));
    }
    if (Math.abs(el.scrollTop - y) > 0.4) el.scrollTop = y;
  };
}
// the notebook's scrollTop that puts an element `top` px below the top of the window
// (with room under the last step, so it can stand at the top of the page like the others)
const room = () => { if (document.getElementById("pv-room")) return; const s = document.createElement("style"); s.id = "pv-room"; s.textContent = ".sm-main::after { content: ''; display: block; height: 900px; flex: none; }"; document.head.append(s); };
const scrollTo = (target, top = 130) => () => {
  room();
  const m = document.querySelector(UI.main), e = typeof target === "function" ? target() : document.querySelector(target);
  return e && m ? Math.max(0, Math.min(m.scrollHeight - m.clientHeight, m.scrollTop + e.getBoundingClientRect().top - top)) : (m ? m.scrollTop : 0);
};

// a point beside an element's middle
const beside = (target, dx, dy = 0) => () => { const r = target().getBoundingClientRect(); return [r.left + r.width / 2 + dx, r.top + r.height / 2 + dy]; };

// ---- the two tools: a take's own is TOOL (its last step on the page)
// a part of the plot, as fractions of its area (0,0 top left; 1,1 bottom right; past it for the axes and the p column)
UI.zone = (id, x0, y0, x1, y1, title = TOOL) => () => { const g = UI.plot(title)(), s = g._fullLayout._size; return UI.over(g, "pv-zn-" + id, s.l + s.w * x0, s.t + s.h * y0, s.l + s.w * x1, s.t + s.h * y1); };
// a part of the plot in its axes' own numbers (a group is its place, 0 1 2)
UI.data = (id, x0, x1, y0, y1, title = TOOL) => () => { const g = UI.plot(title)(), f = g._fullLayout, X = (v) => f.xaxis._offset + f.xaxis.c2p(v), Y = (v) => f.yaxis._offset + f.yaxis.c2p(v); return UI.over(g, "pv-dt-" + id, Math.min(X(x0), X(x1)), Math.min(Y(y0), Y(y1)), Math.max(X(x0), X(x1)), Math.max(Y(y0), Y(y1))); };
UI.names = () => { const g = UI.plot(TOOL)(), s = g._fullLayout._size; return UI.over(g, "pv-names", 4, s.t, s.l - 2, s.t + s.h); };      // the rows' names
UI.pcol = () => { const g = UI.plot(TOOL)(), s = g._fullLayout._size; return UI.over(g, "pv-pcol", s.l + s.w + 4, s.t - 20, s.l + s.w + 52, s.t + s.h); };   // the adjusted p column
UI.said = (re, title = TOOL) => () => { const g = UI.plot(title)(), r = g.getBoundingClientRect(), a = [...g.querySelectorAll(".annotation-text, .annotation text")].find((e) => re.test(e.textContent)); if (!a) return null; const q = a.getBoundingClientRect(); return UI.over(g, "pv-sd", q.left - r.left - 8, q.top - r.top - 5, q.right - r.left + 8, q.bottom - r.top + 5); };
UI.pick = (label) => within(TOOL, `button[aria-label="${label}"]`);                        // a form's menu
UI.gear = () => within(TOOL, 'button[aria-label="Settings"]')();
UI.more = () => within(TOOL, "button", /^More settings/)();
UI.side = (label) => vis(`button[aria-label="${label}"]`);                                 // a menu in the views' sidebar
const drawn = (re) => () => { const g = UI.plot(TOOL)(); return !!g?.querySelector(".main-svg") && (!re || re.test(step(TOOL)().innerText)); };
UI.bar = (title) => () => { const g = UI.plot(title)(), r = g.getBoundingClientRect(), b = [...g.querySelectorAll(".cbfills, .cbbg")].map((e) => e.getBoundingClientRect()).filter((q) => q.height > 60 && q.width > 3).sort((p, q) => p.width - q.width)[0]; return b && UI.over(g, "pv-bar", b.left - r.left - 6, b.top - r.top - 6, b.right - r.left + 26, b.bottom - r.top + 6); };

UI.acc = (name) => vis("button.sm-ui-acc-head", new RegExp("^" + name));                    // a section of the views' sidebar
UI.menu = (re) => vis("button, [role=menuitem], [role=radio], [role=option]", re);           // a line of an open menu
UI.item = (re) => () => [...document.querySelectorAll("body *")].filter((e) => e.offsetParent && e.children.length <= 3 && re.test(e.textContent.trim())).pop();
// the views' sidebar follows the step in view: its first open is waited for
const sidebar = [0.02, { do: "wait", until: () => !!UI.view("(Samples|Images|Ratios|Table)")(), label: "the sidebar", max: 60 }];
// a block of a heatmap's squares, from one corner's (row, column) to the other's
UI.block = (title, id, y0, x0, y1, x1) => () => { const a = UI.box(title, y0, x0)(), b = UI.box(title, y1, x1)(), g = UI.plot(title)(), n = (e, k) => parseFloat(e.style[k]); return UI.over(g, "pv-bk-" + id, n(a, "left") - g.offsetLeft, n(a, "top") - g.offsetTop, n(b, "left") + n(b, "width") - g.offsetLeft, n(b, "top") + n(b, "height") - g.offsetTop); };

// an open menu's choice, waited for before the cursor heads to it
const opened = (t, target) => [t, { do: "wait", until: () => !!target(), label: "the menu", max: 30 }];
// a press off film, on whatever a target finds
const pressed = (t) => () => press(typeof t === "function" ? t() : document.querySelector(t));
// a menu opened and answered off film: [the menu's target, the choice's own title]
const chosen = (menu, title) => [pressed(menu), () => { const e = UI.opt(title)() || UI.item(new RegExp("^" + title.replace(/[+]/g, "\\$&") + "$"))(); return !!e && press(e.closest("button, .sm-ui-opt") || e); }];
// a categories field's Choose, by its label; one of the names in its list
const pickIn = (tool, label) => () => { const l = [...step(tool)().querySelectorAll(".sm-form-label")].find((e) => e.offsetParent && e.textContent.trim() === label), y = l.getBoundingClientRect(); return [...step(tool)().querySelectorAll("button")].filter((e) => e.offsetParent && /^(Choose|Change|Edit)/.test(e.textContent.trim())).find((e) => Math.abs(e.getBoundingClientRect().top + e.getBoundingClientRect().height / 2 - y.top - y.height / 2) < 16); };
UI.close = vis(".sm-ui-picker .sm-ui-pop-x, .sm-ui-pop-x");
const spatial = (re) => vis(".sm-ui-opt", re);
// the tool list's own scroll, to its end where Advanced analysis is
const toEnd = (t0) => scrollEl(".sm-tools", [[0, 0], [t0, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.8);
const advanced = vis(".sm-tools button, .sm-tools a, .sm-tools [role=button]", /^Advanced analysis/);
const add = (name) => vis(`button[aria-label="Add ${name}"]`);
// a row's own adjusted p, right of the plot
UI.p = (title, y) => () => { const g = UI.plot(title)(), f = g._fullLayout, z = f._size, b = f.yaxis._offset + UI.at(g, "yaxis", y), h = Math.min(14, Math.abs(f.yaxis.c2p(1) - f.yaxis.c2p(0)) / 2); return UI.over(g, "pv-p-" + y.replace(/\W/g, ""), z.l + z.w + 6, b - h, z.l + z.w + 58, b + h); };
const lib = () => !!add(MIX)();                                                             // the Advanced analysis cards are up
const result = (tool) => () => !!UI.plot(tool)()?._fullLayout && !/Drawing|Reading/.test(step(tool)().innerText) && !!within(tool, "button", /^Rerun$/)();
// a row's dot and its line: between two numbers of the x axis, in points
UI.ci = (title, y, lo, hi) => () => { const g = UI.plot(title)(), f = g._fullLayout, k = Math.abs(f.xaxis.range[1]) < 1 ? 100 : 1, X = (v) => f.xaxis._offset + f.xaxis.c2p(v / k), b = f.yaxis._offset + UI.at(g, "yaxis", y); return UI.over(g, "pv-ci", X(lo), b - 13, X(hi), b + 13); };
// images of the Images view: from place x0 to x1 (a group is its place, 0 1 2), between two shares in %, with room for the dots
UI.shares = (id, x0, x1, lo, hi) => () => { const g = UI.plot(TOOL)(), k = Math.abs(g._fullLayout.yaxis.range[1]) < 1.5 ? 100 : 1; return UI.data(id, x0 - 0.025, x1 + 0.025, (lo - 0.6) / k, (hi + 0.6) / k)(); };

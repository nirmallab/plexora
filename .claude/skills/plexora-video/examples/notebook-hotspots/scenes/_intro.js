// ================================ the tissue ===================================
// Every cell of a tumor is one dot. HOT is the app's own color for a hotspot; the three kinds have the colors of its shared map.
const HOT = "#f07a1e", CELL = "#3b424b", TCELL = "#f4efe2", KIND3 = ["#4aa3e0", "#22b589", "#a48be0"], BOTH = "#f2a516";
const num = (n) => n.toLocaleString("en-US");
// a tumor in a box: xy (0 to 1, flat), and a color for each cell given its number (null leaves it out)
function tissue(g, xy, X, Y, s, r, color, a = 1) {
  const by = new Map(); for (let i = 0; i < xy.length / 2; i++) { const c = color(i); if (c) (by.get(c) || by.set(c, []).get(c)).push(i); }
  g.globalAlpha = a; for (const [c, k] of by) { g.fillStyle = c; g.beginPath(); for (const i of k) { const x = X + xy[2 * i] * s, y = Y + xy[2 * i + 1] * s; g.moveTo(x + r, y); g.arc(x, y, r, 0, 6.3); } g.fill(); } g.globalAlpha = 1;
}
// ================================ opening ===================================
// Narration a01-a05 at V (the take's own `voice`)
const V = [3.1, 12.7, 20.9, 37.9, 47.3], END = 54.5;
const SP = D.pair[0], GA = D.pair[1], F = D.focal, LEFT = { x: 130, y: 90, s: 760 }, RIGHT = { x: 1030, y: 90, s: 760 }, MID = { x: 580, y: 90, s: 760 }, BIG = { x: 130, y: 90, s: 900 };
const box = (a, b, e) => ({ x: L(a.x, b.x, e), y: L(a.y, b.y, e), s: L(a.s, b.s, e) });
const count = (s) => (s.match(/1/g) || []).length;
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Hotspots")}</div></div>`));
  T.n = [SP, GA].map((p) => lbl("name", `${num(count(p.t))} CD8 T cells`));
  T.w = [lbl("sub", "Scattered"), lbl("sub", "Gathered")];
  T.h = [SP, GA].map((p) => ({ n: lbl("num", num(count(p.hot))), s: lbl("name", "cells in a hotspot") })); T.h.forEach((q) => { q.n.style.color = HOT; });
  T.in = { n: lbl("num", `${F.t} of ${F.n}`), s: lbl("name", "in this circle") }; T.all = { n: lbl("num", `${Math.round(F.all * 100)} in 100`), s: lbl("name", "in the whole tumor") };
  T.key = lbl("name", `<span style="display:inline-block;width:20px;height:20px;border-radius:10px;background:${TCELL};margin-right:18px;vertical-align:-1px"></span>CD8 T cell`);
  T.yes = lbl("call", "A hotspot"); T.yes.style.color = HOT;
  T.q = [["CD8 T cells", 0], ["Macrophages", 1], ["Blood vessels", 2]].map(([n, i]) => { const e = lbl("call", n); e.style.color = KIND3[i]; return e; }); T.qs = lbl("call", "In the same places?");
}
function intro(t) {
  const g = cx, out = 1 - acc(t, END, 0.45), go = acc(t, 2.7, 0.5); cx.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.6); put(T.ttl, 960, 510);
  const show = (a, b, d = 0.5) => dec(t, a, d) * (1 - acc(t, b, 0.35)) * out, gone = 1 - acc(t, V[4] - 0.4, 0.4);
  // the gathered tumor: alone in the middle, then on the right, then close up, then on the right again
  const zoom = mov(t, V[2] + 0.2, 1.4) - mov(t, V[3] - 0.7, 1.1), near = mov(t, V[2] + 1.4, 1.3) - mov(t, V[2] + 11.2, 1.6);
  const b = box(box(MID, RIGHT, mov(t, V[1] - 0.6, 1.0)), BIG, zoom), z = L(1, 3.0, near), wave = 1.5 * cl((t - V[2] - 13.6) / 2.6);
  const bx = Math.min(0, Math.max(b.s - b.s * z, b.s / 2 - F.x * b.s * z)), by = Math.min(0, Math.max(b.s - b.s * z, b.s / 2 - F.y * b.s * z));
  const seen = dec(t, V[0] - 0.1, 1.0) * gone * out, lit = mov(t, V[0] + 0.7, 0.9), one = mov(t, V[2] + 10.8, 0.4);
  g.save(); g.beginPath(); g.roundRect(b.x, b.y, b.s, b.s, 14); g.fillStyle = "#0b0e11"; g.globalAlpha = seen; g.fill(); g.globalAlpha = 1; g.clip();
  const tc = mix(CELL, TCELL, lit), r = L(2.5, 5.4, (z - 1) / 2) * b.s / 760;
  tissue(g, GA.xy, b.x + bx, b.y + by, b.s * z, r, (i) => (GA.hot[i] === "1" && Math.hypot(GA.xy[2 * i] - F.x, GA.xy[2 * i + 1] - F.y) < wave ? HOT : GA.t[i] === "1" ? tc : CELL), seen);
  // the circle round one cell
  const c = mov(t, V[2] + 1.9, 0.9) * (1 - acc(t, V[2] + 14.2, 0.6)) * seen, px = b.x + bx + F.x * b.s * z, py = b.y + by + F.y * b.s * z;
  circle(g, px, py, F.r * b.s * z * mov(t, V[2] + 1.9, 0.9), { stroke: GOLD, w: 4, a: c }); circle(g, px, py, r + 3 + 3 * one, { fill: one > 0 ? mix(TCELL, HOT, one) : TCELL, a: c });
  g.restore();
  // the scattered one
  const s = (mov(t, V[1] - 0.2, 0.8) * (1 - zoom)) * gone * out, wl = 1.5 * cl((t - V[3] + 0.2) / 0.8);
  if (s > 0) { g.beginPath(); g.roundRect(LEFT.x, LEFT.y, LEFT.s, LEFT.s, 14); g.globalAlpha = s; g.fillStyle = "#0b0e11"; g.fill(); g.globalAlpha = 1; tissue(g, SP.xy, LEFT.x, LEFT.y, LEFT.s, 2.5, (i) => (SP.hot[i] === "1" && wl > 0.2 ? null : SP.t[i] === "1" ? TCELL : CELL), s); tissue(g, SP.xy, LEFT.x, LEFT.y, LEFT.s, 5, (i) => (SP.hot[i] === "1" && wl > 0.2 ? HOT : null), s); }
  [LEFT, RIGHT].forEach((q, i) => {
    const m = q.x + q.s / 2; put(T.n[i], m, 905, { o: show(V[1] + 1.4, V[2] - 0.3) }); put(T.w[i], m, 955, { o: show(V[1] + [4.1, 6.3][i], V[2] - 0.3) });
    put(T.h[i].n, m - 150, 925, { ax: 1, o: show(V[3] + [0.7, 3.4][i], V[4] - 0.4) }); put(T.h[i].s, m - 120, 930, { ax: 0, o: show(V[3] + [0.9, 3.6][i], V[4] - 0.4) });
  });
  const RX = 1130; put(T.key, RX, 170, { ax: 0, o: show(V[2] + 1.4, V[3] - 0.8) });
  put(T.in.n, RX, 330, { ax: 0, o: show(V[2] + 5.6, V[3] - 0.8) }); put(T.in.s, RX, 410, { ax: 0, o: show(V[2] + 5.0, V[3] - 0.8) });
  put(T.all.n, RX, 560, { ax: 0, o: show(V[2] + 9.2, V[3] - 0.8) }); put(T.all.s, RX, 640, { ax: 0, o: show(V[2] + 7.9, V[3] - 0.8) }); put(T.yes, RX, 800, { ax: 0, o: show(V[2] + 13.2, V[3] - 0.8) });
  T.q.forEach((e, i) => put(e, 960, 330 + i * 110, { o: show(V[4] + [2.3, 3.4, 4.4][i], END) })); put(T.qs, 960, 740, { o: show(V[4] + 5.2, END) });
}
// ================================ the size of the circle ===================================
// Narration c04 at 0.5: thirty at 3.0, two hundred at 7.4, pick a size at 9.2
const RO = 14.3, RW = 560, RT = [3.0, 0.6, 7.4];
function buildRadius() { T.r = D.radii.map((q) => lbl("call", `${q.r} pixels`)); T.r.forEach((e) => { e.style.fontSize = "44px"; }); T.rh = lbl("name", "CD8 T cells, the same tumor"); T.pick = lbl("name gold", "Does your answer hold at another size?"); }
function radius(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, RO, 0.4); put(T.rh, 960, 110, { o: dec(t, 0.3, 0.6) * out });
  D.radii.forEach((q, i) => {
    const o = dec(t, RT[i], 0.7) * out, x = 80 + i * (RW + 40), y = 210; cx.globalAlpha = o; cx.fillStyle = "#0b0e11"; cx.beginPath(); cx.roundRect(x, y, RW, RW, 14); cx.fill(); cx.globalAlpha = 1;
    tissue(cx, GA.xy, x, y, RW, 2.1, (k) => (q.hot[k] === "1" ? HOT : GA.t[k] === "1" ? "#a9b0b6" : CELL), o);
    circle(cx, x + RW / 2 - 130, y + RW + 85, Math.max(3, q.r / GA.side * RW), { stroke: GOLD, w: 3, a: o }); put(T.r[i], x + RW / 2 - 50, y + RW + 85, { ax: 0, o });
  });
  put(T.pick, 960, 1000, { o: dec(t, 9.4, 0.6) * out });
}
// ================================ chance ===================================
// Narration e01 at 0.5, e02 at 14.9. One map of hotspots over the other, slid about; what they share, each time, on the right
const S = D.slide, CB = { x: 110, y: 100, s: 840 }, CHO = 21.6, HOLD = [7.6, 11.6, 12.7, 13.6], NX = 1090, NW = 680, NY = 760;
const lit = (s) => [...s].flatMap((c, i) => (c === "1" ? [i] : [])), SA = lit(S.a), SB = lit(S.b);
function buildChance() {
  T.k = [["CD8 T cell hotspots", 0], ["Macrophage hotspots", 1]].map(([n, i]) => lbl("name", `<span style="display:inline-block;width:20px;height:20px;border-radius:10px;background:${KIND3[i]};margin-right:18px;vertical-align:-1px"></span>${n}`));
  T.k.push(lbl("name", `<span style="display:inline-block;width:20px;height:20px;border-radius:10px;background:${BOTH};margin-right:18px;vertical-align:-1px"></span>Both`));
  T.c = lbl("name", "By chance"); T.re = lbl("name gold", "The real one"); T.ax = lbl("sub", "How much they share"); T.lo = lbl("sub", "Less"); T.hi = lbl("sub", "More");
}
const MAX = Math.max(S.seen, ...S.runs.map((r) => r[2])) * 1.06, nx = (v) => NX + v / MAX * NW;
// where the sliding map stands at t, and how many shifts are counted by then
function slid(t) {
  const at = (i) => (i < 0 ? [0, 0] : S.runs[Math.min(i, S.runs.length - 1)]); if (t < HOLD[0]) return { v: [0, 0], n: 0 };
  let i = 0, t0 = HOLD[0], d = 1.5, n = 0;               // the first two are slow, the rest hurry
  while (i < S.runs.length && t >= t0 + d) { n = i + 1; t0 += d + (i === 0 ? 1.4 : i === 1 ? 0.3 : 0.02); i++; d = i === 1 ? 0.8 : Math.max(0.045, 0.3 * Math.pow(0.8, i - 1)); if (t < t0) return { v: at(i - 1), n }; }
  if (i >= S.runs.length) { const e = mov(t, 15.0, 0.9), l = at(S.runs.length - 1); return { v: [l[0] * (1 - e), l[1] * (1 - e)], n: S.runs.length }; }
  const e = mov(t, t0, d), p = at(i - 1), q = at(i); return { v: [L(p[0], q[0], e), L(p[1], q[1], e)], n };
}
function chance(t) {
  const g = cx, out = 1 - acc(t, CHO, 0.4), o = dec(t, 0.1, 0.8) * out, { v, n } = slid(t); g.clearRect(0, 0, 1920, 1080);
  g.save(); g.beginPath(); g.roundRect(CB.x, CB.y, CB.s, CB.s, 14); g.globalAlpha = o; g.fillStyle = "#0b0e11"; g.fill(); g.globalAlpha = 1; g.clip();
  tissue(g, S.xy, CB.x, CB.y, CB.s, 2.2, () => "#2b3138", o);
  const cell = 0.006, grid = new Map(), key = (x, y) => Math.floor(x / cell) * 4096 + Math.floor(y / cell); SB.forEach((i) => { const k = key(S.xy[2 * i] + v[0] + 1, S.xy[2 * i + 1] + v[1] + 1); (grid.get(k) || grid.set(k, []).get(k)).push(i); });
  const met = new Set(SA.filter((i) => { const x = S.xy[2 * i] + 1, y = S.xy[2 * i + 1] + 1; for (let a = -1; a < 2; a++) for (let b = -1; b < 2; b++) for (const j of grid.get(key(x + a * cell, y + b * cell)) || []) if (Math.hypot(S.xy[2 * j] + v[0] + 1 - x, S.xy[2 * j + 1] + v[1] + 1 - y) < cell) return true; return false; }));
  const dots = (list, dx, dy, r, c, a) => { g.globalAlpha = a; g.fillStyle = c; g.beginPath(); list.forEach((i) => { const x = CB.x + (S.xy[2 * i] + dx) * CB.s, y = CB.y + (S.xy[2 * i + 1] + dy) * CB.s; g.moveTo(x + r, y); g.arc(x, y, r, 0, 6.3); }); g.fill(); g.globalAlpha = 1; };
  dots(SA, 0, 0, 4, KIND3[0], o); dots(SB, v[0], v[1], 4, KIND3[1], o * 0.8); dots([...met], 0, 0, 5, BOTH, o); g.restore();
  T.k.forEach((e, i) => put(e, NX, 170 + i * 60, { ax: 0, o: dec(t, [0.4, 0.6, 1.0][i], 0.5) * out }));
  // what each shift shared
  const ax = dec(t, HOLD[0], 0.6) * out, bins = 26, tall = {}; line(g, NX, NY, NX + NW, NY, "#5a626b", 2, ax); put(T.ax, NX + NW / 2, NY + 45, { o: ax }); put(T.lo, NX, NY + 45, { ax: 0, o: ax }); put(T.hi, NX + NW, NY + 45, { ax: 1, o: ax });
  S.runs.slice(0, n).forEach((r, i) => { const k = Math.round(r[2] / MAX * bins); tall[k] = (tall[k] || 0) + 1; circle(g, NX + k / bins * NW, NY - 4 - tall[k] * 23, 9.5, { fill: "#c3cad1", a: out * (n - i > 1 ? 1 : 1) }); });
  put(T.c, nx(S.mean), NY - 330, { o: dec(t, 13.6, 0.5) * out });
  const e = dec(t, 15.9, 0.6); line(g, nx(S.seen), NY, nx(S.seen), NY - 250 * e, GOLD, 5, e * out); put(T.re, nx(S.seen), NY - 285, { o: e * out });
}

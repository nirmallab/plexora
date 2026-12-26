// ================================ opening ===================================
// The tissue stands on the left the whole time; what it says is on the right. V: when each voice line starts (the
// take's `voice`), and the times inside a line are from there.
const V = { a01: 3.1, a02: 14.0, a03: 22.4, a04: 32.8, a05: 41.0, a06: 50.4, a07: 64.1 };
const AT = { ttl: 0.3, dots: 2.9, in: [V.a01 + 0.2, V.a01 + 2.6, V.a01 + 4.5], all: V.a01 + 7.0, zoom: V.a02 + 0.8, ring: V.a02 + 2.7, who: V.a02 + 6.3, pan: V.a03 + 6.2, back: V.a04 + 0.2, mix: V.a04 + 2.0, areas: V.a04 + 5.4,
  is: V.a05 + 1.4, lives: V.a05 + 3.8, share: V.a05 + 5.7, use: V.a06, u: [V.a06 + 1.6, V.a06 + 5.4, V.a06 + 8.9], facts: V.a07, out: V.a07 + 5.4 };
const BOX = { x: 110, y: 90, s: 900 }, C = D.cells, RX = 1090, COL = D.colors, AC = D.areaColors, k_ = (v) => D.kinds.indexOf(v), a_ = (v) => D.areas.indexOf(v);
const SHOWN = ["Epithelial", "Macrophage", "CD8 T cell", "CD4 T cell", "Treg", "B cell", "Endothelial", "Smooth muscle cell"], AREAS = ["Tumor center", "Tumor edge", "T cell area", "B cell area", "Macrophage area", "Muscle", "Vessels"];
const said = { "Epithelial": "Tumor (epithelial)", "Treg": "Regulatory T cell", "Endothelial": "Blood vessel" };
const pl = (n) => n.toLocaleString("en-US");
const dot = (col) => `<span style="display:inline-block;width:20px;height:20px;border-radius:10px;background:${col};margin-right:18px;vertical-align:-1px"></span>`;
// who is in a circle: tumor, macrophages, T cells of every kind, everyone else
const GROUPS = [["Tumor", ["Epithelial"], "Epithelial"], ["Macrophages", ["Macrophage"], "Macrophage"], ["T cells", ["CD4 T cell", "CD8 T cell", "Treg", "T cell"], "CD8 T cell"], ["Others", null, "Immune"]];
function held(near) {
  const n = GROUPS.map((g) => (g[1] ? near.filter((i) => g[1].includes(D.kinds[C[i][0]])).length : 0)); n[3] = near.length - n[0] - n[1] - n[2]; return n;
}
const HELD = { edge: held(D.edge.near), deep: held(D.deep.near) };
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Neighborhood detection")}</div></div>`));
  T.key = SHOWN.map((v) => lbl("name", dot(COL[k_(v)]) + (said[v] || v)));
  T.place = ["Deep inside the tumor", "Right at its edge", "Out in the muscle"].map((v) => lbl("call", v));
  T.near = lbl("big gold", ""); T.nearS = lbl("name", "cells within 30 µm");
  T.who = GROUPS.map((g) => ({ t: lbl("name", dot(COL[k_(g[2])]) + g[0]), n: lbl("pct", "") }));
  T.akey = AREAS.map((v) => lbl("name", dot(AC[a_(v)]) + v)); T.same = lbl("call", "Similar mix, same neighborhood");
  T.is = lbl("call", "What a cell is"); T.lives = lbl("call", "Where it lives"); T.share = lbl("name", "One neighborhood, many cell types");
  T.use = [["Two cell types at a time", "Cell–cell interaction"], ["An area you already know", "Draw an ROI"], ["Areas you don't know yet", "Neighborhood detection"]].map(([a, b], i) => ({ a: lbl("name", a), b: lbl("call", b), i }));
  T.fact = [[pl(D.study.cells), "cells"], [String(D.study.patients), "patients with colorectal cancer"]].map(([a, b]) => ({ n: lbl("num", a), s: lbl("name", b) }));
}
// a cell: its outline, filled, seen through the picture's own window
function cellPath(g, c) { g.beginPath(); for (let i = 4; i < c.length; i += 2) (i === 4 ? g.moveTo(c[i], c[i + 1]) : g.lineTo(c[i], c[i + 1])); g.closePath(); }
// the tissue through a window (box), centered on fx, fy at z pixels a pixel: fill(i, c) gives [color, alpha]
function tissue(g, box, fx, fy, z, on, fill) {
  g.save(); g.beginPath(); g.roundRect(box.x, box.y, box.s, box.s, 14); g.clip(); g.globalAlpha = on; g.fillStyle = "#0a0d11"; g.fillRect(box.x, box.y, box.s, box.s);
  g.translate(box.x + box.s / 2 - fx * z, box.y + box.s / 2 - fy * z); g.scale(z, z); g.lineWidth = 0.8 / z; const half = box.s / 2 / z + 40;
  C.forEach((c, i) => {
    if (Math.abs(c[2] - fx) > half || Math.abs(c[3] - fy) > half) return; const [col, a] = fill(i, c); if (a <= 0) return;
    cellPath(g, c); g.globalAlpha = on * a; g.fillStyle = col; g.fill(); if (z > 1) { g.globalAlpha = on * a * 0.5 * cl(z - 1); g.strokeStyle = "#ffffff"; g.stroke(); }
  });
  g.restore();
}
function intro(t) {
  const g = cx, out = 1 - acc(t, AT.out, 0.5), go = acc(t, 2.7, 0.5); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.6); put(T.ttl, 960, 510);
  const e = C[D.edge.i], d = C[D.deep.i], zin = mov(t, AT.zoom, 1.8) * (1 - mov(t, AT.back, 1.6)), pan = mov(t, AT.pan, 1.3), full = BOX.s / D.side, close = BOX.s / 340, z = Math.exp(L(Math.log(full), Math.log(close), zin));
  const mid = D.side / 2, px = L(e[2], d[2], pan), py = L(e[3], d[3], pan), fx = L(mid, px, Math.min(1, zin * 1.02)), fy = L(mid, py, Math.min(1, zin * 1.02)), sx = (x) => BOX.x + BOX.s / 2 + (x - fx) * z, sy = (y) => BOX.y + BOX.s / 2 + (y - fy) * z;
  const on = dec(t, AT.dots, 1.2) * out, focus = mov(t, AT.who, 0.6) * (1 - mov(t, AT.back, 0.8)), eN = new Set(D.edge.near), dN = new Set(D.deep.near), dim = mov(t, AT.use - 0.2, 0.8);
  const was = mov(t, AT.is - 0.4, 0.7) * (1 - mov(t, AT.lives - 0.3, 0.8));   // what a cell is, once more
  const lit = [a_("Tumor center"), a_("Tumor edge"), a_("Muscle")].map((v, i) => [v, mov(t, AT.in[i], 0.5) * (1 - mov(t, i < 2 ? AT.in[i + 1] : AT.all, 0.5))]), lift = Math.max(...lit.map((v) => v[1])), share = mov(t, AT.share, 0.7) * (1 - mov(t, AT.use - 0.3, 0.6));
  tissue(g, BOX, fx, fy, z, on, (i, c) => {
    // each cell takes its neighborhood's color a little after the one before; the edge shows its cell types again
    const m = Math.min(cl(mov(t, AT.mix, 2.4) * 1.6 - ((c[2] * 7 + c[3] * 13) % 100) / 100 * 0.6), 1 - was), edge = c[1] === a_("Tumor edge"); let col = mix(COL[c[0]], AC[c[1]], edge ? m * (1 - share) : m), a = 0.9;
    if (lift) { const own = lit.find((v) => v[0] === c[1]); a = L(a, own ? L(0.12, 1, own[1] / lift) : 0.12, lift); }
    if (focus) { const near = i === D.edge.i || eN.has(i) ? 1 - pan : 0, deep = i === D.deep.i || dN.has(i) ? pan : 0; a = L(a, L(0.16, 1, Math.max(near, deep)), focus); }
    if (share) a = L(a, edge ? 1 : 0.13, share); a = L(a, 0.16, dim);
    return [col, a];
  });
  g.save(); g.beginPath(); g.roundRect(BOX.x, BOX.y, BOX.s, BOX.s, 14); g.clip();
  const rg = mov(t, AT.ring, 1.0) * (1 - mov(t, AT.back, 0.7));
  if (rg > 0) { circle(g, sx(px), sy(py), 92 * z * rg, { stroke: GOLD, w: 4, a: rg * out }); circle(g, sx(px), sy(py), 92 * z * rg, { fill: GOLD, a: 0.05 * rg }); }
  const mk = mov(t, AT.zoom + 1.0, 0.5) * (1 - mov(t, AT.back, 0.5)); circle(g, sx(px), sy(py), 11 * z, { stroke: "#ffffff", w: 4, a: mk });
  if (focus > 0) [[D.edge, e, 1 - cl(pan * 2)], [D.deep, d, cl(pan * 2 - 1)]].forEach(([q, c, w]) => q.near.forEach((i, j) => { const s = mov(t, AT.who + j * 0.03, 0.4), p = C[i]; line(g, sx(c[2]), sy(c[3]), L(sx(c[2]), sx(p[2]), s), L(sy(c[3]), sy(p[3]), s), "#ffffff", 2, 0.5 * s * focus * w * out); }));
  g.restore();
  // the right side, one thing at a time
  const show = (a, b, w = 0.5) => dec(t, a, w) * (1 - acc(t, b, 0.35)) * out;
  T.key.forEach((q, i) => put(q, RX, L(500, 380, t > AT.back ? 1 : 0) + i * 56, { ax: 0, o: Math.max(show(AT.dots + 0.6 + i * 0.1, AT.zoom - 0.2), was * out) }));
  T.place.forEach((q, i) => put(q, RX, 330, { ax: 0, o: show(AT.in[i], i < 2 ? AT.in[i + 1] - 0.2 : AT.all) }));
  const o2 = show(AT.who, AT.back - 0.1), n = Math.round(L(D.edge.near.length, D.deep.near.length, pan) * cl((t - AT.who) / 0.9)); T.near.textContent = String(n); put(T.near, RX, 300, { ax: 0, o: o2 }); put(T.nearS, RX, 410, { ax: 0, o: o2 });
  T.who.forEach((q, i) => { const o = show(V.a03 + 1.4 + i * 0.5, AT.back - 0.1), y = 530 + i * 92, v = L(HELD.edge[i] / D.edge.near.length, HELD.deep[i] / D.deep.near.length, pan) * mov(t, V.a03 + 1.4 + i * 0.5, 0.8);
    put(q.t, RX, y, { ax: 0, o }); q.n.textContent = String(Math.round(L(HELD.edge[i], HELD.deep[i], pan))); put(q.n, RX + 690, y, { ax: 1, o }); g.globalAlpha = o * 0.95; g.fillStyle = COL[k_(GROUPS[i][2])]; g.fillRect(RX, y + 28, 690 * v, 12); g.globalAlpha = 1; });
  put(T.same, RX, 250, { ax: 0, o: show(V.a04 + 3.0, AT.is - 0.4) });
  T.akey.forEach((q, i) => put(q, RX, 380 + i * 64, { ax: 0, o: Math.min(show(AT.areas + i * 0.12, AT.share - 0.2), 1 - was) }));
  put(T.is, RX, 250, { ax: 0, o: show(AT.is, AT.lives - 0.1) }); put(T.lives, RX, 250, { ax: 0, o: show(AT.lives, AT.use - 0.3) }); put(T.share, RX, 340, { ax: 0, o: show(AT.share + 0.4, AT.use - 0.3) });
  T.use.forEach((q, i) => { const o = show(AT.u[i], AT.facts - 0.3), y = 300 + i * 200; q.a.style.color = GREY; q.b.style.color = i === 2 ? GOLD : "#eef1f4"; put(q.a, RX, y, { ax: 0, o }); put(q.b, RX, y + 62, { ax: 0, o }); });
  T.fact.forEach((q, i) => { const o = show(AT.facts + 0.5 + i * 1.6, AT.out), y = 400 + i * 210; put(q.n, RX, y, { ax: 0, o }); put(q.s, RX, y + 74, { ax: 0, o }); });
}
// ================================ another radius ===================================
// e05 at 0.5: the same tissue in the neighborhoods of 20, 30 and 40 µm, and how many cells keep the same kind
const SQ = [[110, 62], [690, 92], [1270, 123]], ST = { sq: 0.6, forty: 6.4, still: 10.2, twenty: 12.1, gone: 14.3, say: 19.8, out: 22.2 };
function buildSteady() {
  T.um = ["20 µm", "30 µm", "40 µm"].map((v) => lbl("head", v)); T.sm = [0, 1, 2].map(() => lbl("num", "")); T.sl = ["of cells stay in the same kind", "Our run", "of cells stay in the same kind"].map((v) => lbl("sub", v));
  T.ed = ["The edge is gone", "", "The edge is still there"].map((v) => lbl("name gold", v)); T.tr = lbl("call", "Always say how big the circle was.");
}
function steady(t) {
  const g = cx, out = 1 - acc(t, ST.out, 0.4), e = C[D.edge.i], by = [D.steady[0], null, D.steady[1]], ep = a_("Tumor edge"); g.clearRect(0, 0, 1920, 1080);
  SQ.forEach(([x, r], i) => {
    const s = 540, box = { x, y: 130, s }, z = s / D.side, at = [ST.twenty, 0, ST.forty][i], turn = i === 1 ? 1 : mov(t, at, 0.9), o = dec(t, ST.sq + i * 0.2, 0.8) * out, mid = D.side / 2;
    const say = Math.max(mov(t, ST.still, 0.5) * (1 - mov(t, ST.twenty - 0.4, 0.4)) * (i > 0 ? 1 : 0), mov(t, ST.gone, 0.5));
    // until its turn a side picture waits in gray; when the edge is spoken of, only the tumor's two colors stay lit
    tissue(g, box, mid, mid, z, o, (j, c) => { const v = i === 1 ? c[1] : by[i].a[j]; return [mix("#59626c", AC[v], turn), L(0.95, v === ep ? 1 : v === a_("Tumor center") ? 0.75 : 0.16, say * turn)]; });
    const cxx = box.x + s / 2 + (e[2] - mid) * z, cyy = box.y + s / 2 + (e[3] - mid) * z; circle(g, cxx, cyy, r * z * mov(t, ST.sq + 0.5 + i * 0.2, 0.9), { stroke: "#ffffff", w: 4, a: o });
    put(T.um[i], x + s / 2, 84, { o }); const p = i === 1 ? o : dec(t, at, 0.5) * out;
    if (i !== 1) { T.sm[i].textContent = `${Math.round(100 * by[i].same * cl((t - at) / 0.9))}%`; put(T.sm[i], x + s / 2, 740, { o: p }); }
    put(T.sl[i], x + s / 2, i === 1 ? 720 : 806, { o: p }); put(T.ed[i], x + s / 2, 868, { o: i === 1 ? 0 : dec(t, i ? ST.still : ST.gone, 0.5) * out });
  });
  put(T.tr, 960, 970, { o: dec(t, ST.say, 0.5) * out });
}

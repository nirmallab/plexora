// ================================ opening ===================================
// Narration a01-a08 at 3.1, 12.6, 24.7, 36.4, 52.6, 71.0, 78.5, 86.9. The tissue (CRC_34) stands on the left the whole time; what it says is on the right.
const AT = { ttl: 0.3, dots: 2.9, zoom: 12.2, mark: 13.0, line: 14.8, um: 16.7, all: 19.9, only: 22.0, every: 24.5, n1: 27.8, n2: 29.8, mid: 32.6, dir: 36.2, d1: 38.2, d2: 42.6, two: 46.6,
  many: 52.4, mac: 54.0, bc: 57.8, cnt: 63.6, luck: 70.8, shuf: [75.3, 76.6, 78.6], ch: 79.6, real: 82.7, vs: 86.8, v2: 89.6, out: 95.6 };
const BOX = { x: 110, y: 90, s: 900 }, C = D.cells, KIND = C.map((c) => c[0]), F = C[D.focal], TU = C[D.tumor], BK = C[D.back], RX = 1090;
const COL = D.colors, K = (v) => D.kinds.indexOf(v), EP = K("Epithelial"), C8 = K("CD8 T cell"), MA = K("Macrophage"), BC = K("B cell");
const SHOWN = ["Epithelial", "CD8 T cell", "CD4 T cell", "Treg", "B cell", "Macrophage", "Endothelial", "Smooth muscle cell"].map(K);
const said = { "Epithelial": "Tumor (epithelial)", "Treg": "Regulatory T cell", "Endothelial": "Blood vessel" }, pl = (n) => n.toLocaleString("en-US");
const dot = (k) => `<span style="display:inline-block;width:20px;height:20px;border-radius:10px;background:${COL[k]};margin-right:18px;vertical-align:-1px"></span>`;
const NAMED = (k, w) => `<span style="color:${mix("#ffffff", COL[k], 0.7)}">${w}</span>`;
const TC = NAMED(C8, "CD8 T cell"), TM = NAMED(EP, "tumor");
const dist = (i, j) => Math.hypot(C[i][1] - C[j][1], C[i][2] - C[j][2]) * D.um;
const FARS = []; for (let i = 0; i < D.links[0].length; i += 2) FARS.push(dist(D.links[0][i], D.links[0][i + 1]));   // every CD8 T cell to its nearest tumor cell, um
const EPS = KIND.map((k, i) => [k, i]).filter(([k]) => k === EP).map(([, i]) => i).filter((i) => Math.hypot(C[i][1] - F[1], C[i][2] - F[2]) < D.far * 1.9);
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Spatial distance")}</div></div>`));
  T.key = SHOWN.map((k) => lbl("name", dot(k) + (said[D.kinds[k]] || D.kinds[k])));
  T.um = lbl("big gold", `${Math.round(D.far * D.um)} µm`); T.umS = lbl("name", `from this ${TC} to the nearest ${TM} cell`); T.not = lbl("name", "Not the average to all of them"); T.only = lbl("call", "Only the nearest.");
  T.fact = [[pl(D.study.cells), "cells, to every cell type"], [String(D.study.patients), "patients with colorectal cancer"]].map(([a, b]) => ({ n: lbl("num", a), s: lbl("name", b) }));
  T.hist = { t: lbl("name", `Each ${TC} to its nearest ${TM} cell, in this image`), m: lbl("name gold", `Middle value: ${Math.round(D.real)} µm`), a: lbl("sub", "0"), b: lbl("sub", "200 µm") };
  T.way = [[`${TC} <span style="color:#9aa4ae">to</span> ${TM}`, D.far * D.um, GOLD], [`${TM} <span style="color:#9aa4ae">to</span> ${TC}`, D.backfar * D.um, BLUE]].map(([a, v, c]) => { const n = lbl("num", `${Math.round(v)} µm`); n.style.color = c; return { s: lbl("name", a), n }; });
  T.way.forEach((q) => { q.s.style.fontSize = "38px"; }); T.two = lbl("name", "Two different questions"); T.two.style.color = GREY;
  T.near = [["Macrophage", MA], ["B cell", BC]].map(([n, k]) => ({ s: lbl("name", `${dot(k)}Nearest ${n[0] === "B" ? n : n.toLowerCase()}`), n: lbl("num", `${Math.round(D.med[n])} µm`), c: lbl("name", `${pl(D.counts[n])} of them here`), v: D.counts[n], k }));
  T.ask = lbl("name", `From a ${TC}, the middle distance`); T.ask.style.color = GREY;
  T.keep = lbl("name", "Every cell stays where it is."); T.sh = lbl("name", "The names are shuffled."); T.cmp = lbl("name", `${TC} to the nearest ${TM} cell`);
  T.ch = { s: lbl("name", "By chance"), n: lbl("num", `${Math.round(D.chance.slice().sort((a, b) => a - b)[100])} µm`) }; T.re = { s: lbl("name gold", "Real"), n: lbl("num gold", `${Math.round(D.real)} µm`) };
  T.vs = [["Cell–cell interaction", "Who is next door?"], ["Spatial distance", "How far is the nearest one?"]].map(([a, b], i) => { const s = lbl("name", a), n = lbl("call", b); if (i) s.style.color = GOLD; else s.style.color = GREY; return { s, n }; });
}
// a cell: its outline, filled, seen through the picture's own window
function cellPath(g, c) { g.beginPath(); for (let i = 3; i < c.length; i += 2) (i === 3 ? g.moveTo(c[i], c[i + 1]) : g.lineTo(c[i], c[i + 1])); g.closePath(); }
function intro(t) {
  const g = cx, out = 1 - acc(t, AT.out, 0.5), go = acc(t, 2.7, 0.5); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.6); put(T.ttl, 960, 510);
  const zin = mov(t, AT.zoom, 1.8) * (1 - mov(t, AT.every, 1.6)) + mov(t, AT.dir, 1.6) * (1 - mov(t, AT.many - 0.3, 1.6)), full = BOX.s / D.side, close = BOX.s / (D.far * 2.3), z = Math.exp(L(Math.log(full), Math.log(close), zin));
  const mx = D.side / 2, my = D.side / 2, fx = L(mx, (F[1] + TU[1]) / 2, Math.min(1, zin * 1.02)), fy = L(my, (F[2] + TU[2]) / 2, Math.min(1, zin * 1.02)), sx = (x) => BOX.x + BOX.s / 2 + (x - fx) * z, sy = (y) => BOX.y + BOX.s / 2 + (y - fy) * z;
  const span = (a, b, d = 0.7) => mov(t, a, d) * (1 - mov(t, b, d));
  const on = dec(t, AT.dots, 1.2) * out, pair = span(AT.line - 0.6, AT.every) + span(AT.dir + 1.2, AT.many - 0.2), every = span(AT.every + 1.0, AT.dir), macro = span(AT.mac, AT.bc - 0.2), bees = span(AT.bc, AT.cnt - 0.4), count = span(AT.cnt - 0.3, AT.luck), luck = span(AT.luck + 0.2, AT.vs), dim = mov(t, AT.vs, 0.8);
  // which names the cells wear: their own, then three shuffles, then their own again
  let from = KIND, to = KIND, mixAt = 1; AT.shuf.forEach((s, i) => { if (t >= s) { from = i ? D.shuffles[i - 1] : KIND; to = D.shuffles[i]; mixAt = mov(t, s, 0.9); } }); if (t >= AT.real) { from = D.shuffles[2]; to = KIND; mixAt = mov(t, AT.real, 0.8); }
  g.save(); g.beginPath(); g.roundRect(BOX.x, BOX.y, BOX.s, BOX.s, 14); g.clip(); g.globalAlpha = on; g.fillStyle = "#0a0d11"; g.fillRect(BOX.x, BOX.y, BOX.s, BOX.s);
  g.save(); g.translate(BOX.x + BOX.s / 2 - fx * z, BOX.y + BOX.s / 2 - fy * z); g.scale(z, z); g.lineWidth = 0.8 / z;
  const half = BOX.s / 2 / z + 40;
  C.forEach((c, i) => {
    if (Math.abs(c[1] - fx) > half || Math.abs(c[2] - fy) > half) return;
    const e = cl(mixAt * 1.6 - ((c[1] * 7 + c[2] * 13) % 100) / 100 * 0.6), k = e < 0.5 ? from[i] : to[i], flash = from[i] === to[i] ? 0 : 1 - Math.abs(e - 0.5) * 2;
    let a = 0.88; if (pair > 0) a = L(a, i === D.focal || i === D.tumor || (t > AT.dir && i === D.back) ? 1 : k === EP ? 0.42 : 0.16, Math.min(1, pair));
    if (every > 0) a = L(a, k === C8 || k === EP ? 0.95 : 0.12, every); if (macro > 0) a = L(a, k === C8 || k === MA ? 0.95 : 0.12, macro); if (bees > 0) a = L(a, k === C8 || k === BC ? 1 : 0.12, bees); if (count > 0) a = L(a, k === MA || k === BC ? 0.95 : 0.12, count);
    if (luck > 0) a = L(a, k === C8 || k === EP ? 0.95 : 0.12, luck); a = L(a, 0.12, dim);
    cellPath(g, c); g.globalAlpha = on * a * (1 - flash * 0.85); g.fillStyle = COL[k]; g.fill(); if (z > 1) { g.globalAlpha = on * a * 0.5 * cl(z - 1); g.strokeStyle = "#ffffff"; g.stroke(); }
  });
  g.restore();
  const links = (l, a, col = "#ffffff", w = 1.2) => { if (a <= 0) return; g.globalAlpha = a; g.strokeStyle = col; g.lineWidth = w; g.beginPath(); l.forEach((v, i) => { if (i % 2 === 0) { const p = C[v], q = C[l[i + 1]]; g.moveTo(sx(p[1]), sy(p[2])); g.lineTo(sx(q[1]), sy(q[2])); } }); g.stroke(); g.globalAlpha = 1; };
  links(D.links[0], every * mov(t, AT.every + 1.4, 0.9) * 0.62 * out); links(D.near.Macrophage.flat(), macro * mov(t, AT.mac + 0.5, 0.6) * 0.85 * out); links(D.near["B cell"].flat(), bees * mov(t, AT.bc + 0.5, 0.6) * 0.7 * out);
  if (luck > 0) { const n = t >= AT.real ? 0 : AT.shuf.filter((s) => t >= s).length, at = t >= AT.real ? AT.real : n ? AT.shuf[n - 1] : AT.luck; links(D.links[n], luck * 0.7 * mov(t, at + 0.55, 0.4) * out); }
  // one cell, its nearest, and that one's own nearest
  const avg = span(AT.all, AT.only, 0.6); if (avg > 0) EPS.forEach((i) => line(g, sx(F[1]), sy(F[2]), sx(C[i][1]), sy(C[i][2]), "#ffffff", 1.2, 0.16 * avg * out));
  const one = (span(AT.line, AT.every, 0.9) + span(AT.d1, AT.many - 0.2, 0.9)), draw1 = t < AT.every + 1 ? mov(t, AT.line, 1.1) : mov(t, AT.d1, 0.9);
  if (one > 0) { line(g, sx(F[1]), sy(F[2]), L(sx(F[1]), sx(TU[1]), draw1), L(sy(F[2]), sy(TU[2]), draw1), GOLD, 6, one * out); arrow(g, sx(F[1]), sy(F[2]), sx(TU[1]), sy(TU[2]), GOLD, one * out * cl((draw1 - 0.9) * 10)); }
  const two = span(AT.d2, AT.many - 0.2, 0.8); if (two > 0) { const e = mov(t, AT.d2, 0.9); line(g, sx(TU[1]), sy(TU[2]), L(sx(TU[1]), sx(BK[1]), e), L(sy(TU[2]), sy(BK[2]), e), BLUE, 6, two * out); arrow(g, sx(TU[1]), sy(TU[2]), sx(BK[1]), sy(BK[2]), BLUE, two * out * cl((e - 0.9) * 10)); }
  const mk = span(AT.mark, AT.every - 0.2, 0.5) + span(AT.dir + 1.0, AT.many - 0.4, 0.5); circle(g, sx(F[1]), sy(F[2]), 12 * z, { stroke: "#ffffff", w: 4, a: mk * out });
  g.restore();
  // the right side, one thing at a time
  const show = (a, b, d = 0.5) => dec(t, a, d) * (1 - acc(t, b, 0.35)) * out;
  T.key.forEach((e, i) => put(e, RX, 330 + i * 62, { ax: 0, o: show(AT.dots + 0.8 + i * 0.12, AT.zoom - 0.2) }));
  const o1 = show(AT.um, AT.every - 0.2); put(T.um, RX, 380, { ax: 0, o: o1 }); put(T.umS, RX, 490, { ax: 0, o: o1 }); put(T.not, RX, 640, { ax: 0, o: show(AT.all, AT.every - 0.2) * (1 - 0.5 * mov(t, AT.only, 0.5)) }); put(T.only, RX, 720, { ax: 0, o: show(AT.only, AT.every - 0.2) });
  T.fact.forEach((q, i) => { const o = show([AT.n1, AT.n2][i], AT.dir - 0.2), y = 230 + i * 190; put(q.n, RX, y, { ax: 0, o }); put(q.s, RX, y + 74, { ax: 0, o }); });
  const oh = show(AT.mid - 0.4, AT.dir - 0.2); if (oh > 0) {
    const y = 890, w = 700, bins = new Array(40).fill(0); FARS.forEach((v) => { if (v < 200) bins[Math.floor(v / 5)] += 1; }); const top = Math.max(...bins), up = mov(t, AT.mid - 0.3, 0.9);
    g.globalAlpha = oh * 0.9; g.fillStyle = "#7f8b98"; bins.forEach((n, b) => { if (n) g.fillRect(RX + b * w / 40 + 1, y - n / top * 170 * up, w / 40 - 2, n / top * 170 * up); }); g.globalAlpha = 1; line(g, RX, y, RX + w, y, "#4d535c", 2, oh);
    const r = mov(t, AT.mid + 0.7, 0.6), X = RX + D.real / 200 * w; line(g, X, y, X, y - 200 * r, GOLD, 5, oh * r); put(T.hist.m, X + 14, y - 196, { ax: 0, o: oh * r }); }
  put(T.hist.t, RX, 640, { ax: 0, o: oh }); put(T.hist.a, RX, 914, { ax: 0, o: oh }); put(T.hist.b, RX + 700, 914, { ax: 1, o: oh }); if (oh <= 0) put(T.hist.m, 0, 0, { o: 0 });
  T.way.forEach((q, i) => { const o = show([AT.d1, AT.d2][i], AT.many - 0.3), y = 330 + i * 230; put(q.s, RX, y, { ax: 0, o }); put(q.n, RX, y + 84, { ax: 0, o }); }); put(T.two, RX, 830, { ax: 0, o: show(AT.two, AT.many - 0.3) });
  put(T.ask, RX, 260, { ax: 0, o: show(AT.mac, AT.luck - 0.2) });
  T.near.forEach((q, i) => { const o = show([AT.mac + 0.5, AT.bc + 0.4][i], AT.luck - 0.2), y = 360 + i * 270, w = mov(t, AT.cnt + 0.2, 1.0) * o; put(q.s, RX, y, { ax: 0, o }); put(q.n, RX, y + 82, { ax: 0, o }); put(q.c, RX, y + 190, { ax: 0, o: show(AT.cnt + 0.3, AT.luck - 0.2) }); g.globalAlpha = w; g.fillStyle = COL[q.k]; g.fillRect(RX, y + 142, 700 * q.v / D.counts.Macrophage * mov(t, AT.cnt, 1.0), 14); g.globalAlpha = 1; });
  put(T.keep, RX, 260, { ax: 0, o: show(AT.luck + 2.4, AT.vs - 0.2) }); put(T.sh, RX, 320, { ax: 0, o: show(AT.shuf[0], AT.vs - 0.2) });
  const oc = show(AT.ch - 0.4, AT.vs - 0.2), or = show(AT.real, AT.vs - 0.2); put(T.cmp, RX, 470, { ax: 0, o: oc }); [[T.ch, oc, 560, D.chance.slice().sort((a, b) => a - b)[100], "#7f8b98", AT.ch], [T.re, or, 740, D.real, GOLD, AT.real]].forEach(([q, o, y, v, c, a]) => {
    put(q.s, RX, y, { ax: 0, o }); put(q.n, RX + 190, y, { ax: 0, o }); g.globalAlpha = o; g.fillStyle = c; g.fillRect(RX, y + 58, 700 * v / D.real * mov(t, a, 0.9), 14); g.globalAlpha = 1; });
  T.vs.forEach((q, i) => { const o = show([AT.vs + 0.2, AT.v2][i], AT.out + 0.2), y = 400 + i * 210; put(q.s, RX, y, { ax: 0, o }); put(q.n, RX, y + 64, { ax: 0, o }); });
}
// the head of an arrow, at the edge of the cell it points at
function arrow(g, x1, y1, x2, y2, col, a) { if (a <= 0) return; const n = Math.atan2(y2 - y1, x2 - x1), x = x2, y = y2; g.globalAlpha = a; g.fillStyle = col; g.beginPath(); g.moveTo(x, y); g.lineTo(x - 26 * Math.cos(n - 0.42), y - 26 * Math.sin(n - 0.42)); g.lineTo(x - 26 * Math.cos(n + 0.42), y - 26 * Math.sin(n + 0.42)); g.closePath(); g.fill(); g.globalAlpha = 1; }

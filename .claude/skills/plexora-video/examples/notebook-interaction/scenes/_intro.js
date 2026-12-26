// ================================ opening ===================================
// Narration a01-a07 at 3.1, 10.6, 19.2, 29.6, 38.9, 49.0, 56.9. The tissue stands on the left the whole time; what it says is on the right.
const AT = { ttl: 0.3, dots: 2.9, zoom: 10.4, ring: 13.0, who: 15.2, back: 19.0, n1: 20.6, n2: 22.6, n3: 26.0, tum: 29.4, pct: 31.2, pair: 38.7, shuf: [42.6, 44.7, 46.4], hist: 48.8, line: 50.6, low: 53.4, next: 56.8, talk: 58.8, out: 61.6 };
const BOX = { x: 110, y: 90, s: 900 }, C = D.cells, KIND = C.map((c) => c[0]), FC = C[D.focal], NEAR = new Set(D.near), RX = 1090;
const COL = D.colors, EP = D.kinds.indexOf("Epithelial"), C4 = D.kinds.indexOf("CD4 T cell"), C8 = D.kinds.indexOf("CD8 T cell");
const SHOWN = ["Epithelial", "CD8 T cell", "CD4 T cell", "Treg", "B cell", "Macrophage", "Endothelial", "Smooth muscle cell"].map((v) => D.kinds.indexOf(v));
const said = { "Epithelial": "Tumor (epithelial)", "Treg": "Regulatory T cell", "Endothelial": "Blood vessel" };
const pl = (n) => n.toLocaleString("en-US");
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Cell–cell interaction")}</div></div>`));
  T.key = SHOWN.map((k) => lbl("name", `<span style="display:inline-block;width:20px;height:20px;border-radius:10px;background:${COL[k]};margin-right:18px;vertical-align:-1px"></span>${said[D.kinds[k]] || D.kinds[k]}`));
  T.near = lbl("big gold", String(D.near.length)); T.nearS = lbl("name", "neighbors within 30 µm");
  const by = {}; D.near.forEach((i) => { by[KIND[i]] = (by[KIND[i]] || 0) + 1; });
  T.by = Object.entries(by).map(([k, n]) => [+k, n]).filter(([k]) => !/Unknown|^Immune|^T cell/.test(D.kinds[k])).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([k, n]) => lbl("name", `<span style="display:inline-block;width:20px;height:20px;border-radius:10px;background:${COL[k]};margin-right:18px;vertical-align:-1px"></span>${n} ${said[D.kinds[k]] || D.kinds[k]}`)); T.by.push(lbl("name", `${D.near.length - T.by.reduce((a, e) => a + parseInt(e.textContent, 10), 0)} others`)); T.by[T.by.length - 1].style.color = GREY;
  T.fact = [[pl(D.study.cells), "cells"], [String(D.study.patients), "patients"], [String(Math.round(D.study.around)), "neighbors each, on average"]].map(([a, b]) => ({ n: lbl("num", a), s: lbl("name", b) }));
  T.pct = lbl("big", `${Math.round(D.study.tumor * 100)}%`); T.pct.style.color = COL[EP]; T.pctS = lbl("name", "of all the cells are tumor");
  T.pair = lbl("name", `<span style="color:${COL[C4]}">CD4 T cells</span> next to <span style="color:${COL[C8]}">CD8 T cells</span>`); T.pair.style.fontSize = "38px";
  T.real = { n: lbl("big gold", ""), s: lbl("name", "pairs of neighbors") }; T.sh = D.shuffles.map((_, i) => ({ s: lbl("name", `Shuffle ${i + 1}`), n: lbl("num", "") }));
  T.h = D.pairs.map((p, i) => ({ t: lbl("name", i ? `<span style="color:${COL[C8]}">CD8 T cells</span> next to <span style="color:${COL[EP]}">tumor</span>` : `<span style="color:${COL[C4]}">CD4 T cells</span> next to <span style="color:${COL[C8]}">CD8 T cells</span>`),
    r: lbl("name gold", `Real: ${pl(p.real)}`), l: lbl("sub", "1,000 shuffles"), v: lbl("tag " + (i ? "low" : "high"), i ? "Apart" : "Together") }));
  T.h.forEach((q, i) => { q.v.style.color = i ? "#a9d0ff" : "#ffb3a6"; q.v.style.background = i ? "rgba(70,130,220,0.22)" : "rgba(232,93,63,0.2)"; });
  T.next = lbl("call", "They're next door."); T.talk = lbl("call", "Are they talking? This can't tell you."); T.talk.style.color = GREY; T.talk.style.fontSize = "44px";
}
// a cell: its outline, filled, seen through the picture's own window
function cellPath(g, c) { g.beginPath(); for (let i = 3; i < c.length; i += 2) (i === 3 ? g.moveTo(c[i], c[i + 1]) : g.lineTo(c[i], c[i + 1])); g.closePath(); }
function intro(t) {
  const g = cx, out = 1 - acc(t, AT.out, 0.5), go = acc(t, 2.7, 0.5); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.6); put(T.ttl, 960, 510);
  const zin = mov(t, AT.zoom, 1.8) * (1 - mov(t, AT.back, 1.6)), full = BOX.s / D.side, close = BOX.s / 330, z = Math.exp(L(Math.log(full), Math.log(close), zin));
  const mx = D.side / 2, my = D.side / 2, fx = L(mx, FC[1], Math.min(1, zin * 1.02)), fy = L(my, FC[2], Math.min(1, zin * 1.02)), sx = (x) => BOX.x + BOX.s / 2 + (x - fx) * z, sy = (y) => BOX.y + BOX.s / 2 + (y - fy) * z;
  const on = dec(t, AT.dots, 1.2) * out, focus = mov(t, AT.who, 0.6) * (1 - mov(t, AT.back, 0.8)), tumor = mov(t, AT.tum, 0.7) * (1 - mov(t, AT.pair - 0.4, 0.6)), pairs = mov(t, AT.pair, 0.7) * (1 - mov(t, AT.next + 0.2, 0.7)), dim = mov(t, AT.next, 0.8);
  // which names the cells wear: their own, then three shuffles, then their own again
  let from = KIND, to = KIND, mixAt = 1; AT.shuf.forEach((s, i) => { if (t >= s) { from = i ? D.shuffles[i - 1] : KIND; to = D.shuffles[i]; mixAt = mov(t, s, 0.9); } }); if (t >= AT.line) { from = D.shuffles[2]; to = KIND; mixAt = mov(t, AT.line, 0.8); }
  g.save(); g.beginPath(); g.roundRect(BOX.x, BOX.y, BOX.s, BOX.s, 14); g.clip(); g.globalAlpha = on; g.fillStyle = "#0a0d11"; g.fillRect(BOX.x, BOX.y, BOX.s, BOX.s);
  g.translate(BOX.x + BOX.s / 2 - fx * z, BOX.y + BOX.s / 2 - fy * z); g.scale(z, z); g.lineWidth = 0.8 / z;
  const pad = 40, half = BOX.s / 2 / z + pad;
  C.forEach((c, i) => {
    if (Math.abs(c[1] - fx) > half || Math.abs(c[2] - fy) > half) return;
    const e = cl(mixAt * 1.6 - ((c[1] * 7 + c[2] * 13) % 100) / 100 * 0.6), k = e < 0.5 ? from[i] : to[i], flash = from[i] === to[i] ? 0 : 1 - Math.abs(e - 0.5) * 2;
    let a = 0.88; if (focus) a = L(a, i === D.focal || NEAR.has(i) ? 1 : 0.16, focus); if (tumor) a = L(a, k === EP ? 0.95 : 0.14, tumor); if (pairs) a = L(a, k === C4 || k === C8 ? 1 : 0.13, pairs); a = L(a, 0.12, dim);
    cellPath(g, c); g.globalAlpha = on * a * (1 - flash * 0.85); g.fillStyle = COL[k]; g.fill(); if (z > 1) { g.globalAlpha = on * a * 0.5 * cl(z - 1); g.strokeStyle = "#ffffff"; g.stroke(); }
  });
  g.restore(); g.save(); g.beginPath(); g.roundRect(BOX.x, BOX.y, BOX.s, BOX.s, 14); g.clip();
  // the lines between CD4 and CD8 T cells that are neighbors, under the names they wear now
  if (pairs > 0) { const n = t >= AT.line ? 0 : AT.shuf.filter((s) => t >= s).length, k = D.links[n], a = pairs * out * 0.85 * (n || t >= AT.line ? mov(t, (t >= AT.line ? AT.line : AT.shuf[n - 1]) + 0.55, 0.4) : 1); g.globalAlpha = a; g.strokeStyle = "#ffffff"; g.lineWidth = 1.3; g.beginPath(); for (let i = 0; i < k.length; i += 2) { const p = C[k[i]], q = C[k[i + 1]]; g.moveTo(sx(p[1]), sy(p[2])); g.lineTo(sx(q[1]), sy(q[2])); } g.stroke(); g.globalAlpha = 1; }
  const rg = mov(t, AT.ring, 1.0) * (1 - mov(t, AT.back, 0.7)); if (rg > 0) { circle(g, sx(FC[1]), sy(FC[2]), 92 * z * rg, { stroke: GOLD, w: 4, a: rg * out }); circle(g, sx(FC[1]), sy(FC[2]), 92 * z * rg, { fill: GOLD, a: 0.05 * rg }); }
  const mk = mov(t, AT.zoom + 1.2, 0.5) * (1 - mov(t, AT.back, 0.5)); circle(g, sx(FC[1]), sy(FC[2]), 11 * z, { stroke: "#ffffff", w: 4, a: mk });
  if (focus > 0) D.near.forEach((i, j) => { const e = mov(t, AT.who + j * 0.03, 0.4) * focus, p = C[i]; line(g, sx(FC[1]), sy(FC[2]), L(sx(FC[1]), sx(p[1]), e), L(sy(FC[2]), sy(p[2]), e), "#ffffff", 2, 0.55 * e * out); });
  g.restore();
  // the right side, one thing at a time
  const show = (a, b, d = 0.5) => dec(t, a, d) * (1 - acc(t, b, 0.35)) * out;
  T.key.forEach((e, i) => put(e, RX, 330 + i * 62, { ax: 0, o: show(AT.dots + 0.6 + i * 0.12, AT.zoom - 0.2) }));
  const on2 = show(AT.who, AT.back - 0.2); T.near.textContent = String(Math.round(D.near.length * cl((t - AT.who) / 0.9))); put(T.near, RX, 330, { ax: 0, o: on2 }); put(T.nearS, RX, 440, { ax: 0, o: on2 }); T.by.forEach((e, i) => put(e, RX, 540 + i * 60, { ax: 0, o: show(AT.who + 0.7 + i * 0.12, AT.back - 0.2) }));
  T.fact.forEach((q, i) => { const o = show([AT.n1, AT.n2, AT.n3][i], AT.tum - 0.2), y = 300 + i * 210; put(q.n, RX, y, { ax: 0, o }); put(q.s, RX, y + 74, { ax: 0, o }); });
  const o4 = show(AT.pct, AT.pair - 0.4); put(T.pct, RX, 480, { ax: 0, o: o4 }); put(T.pctS, RX, 590, { ax: 0, o: o4 });
  const o5 = show(AT.pair + 0.3, AT.hist - 0.3); put(T.pair, RX, 240, { ax: 0, o: o5 }); T.real.n.textContent = pl(D.pairs[0].real); put(T.real.n, RX, 350, { ax: 0, o: o5 }); put(T.real.s, RX, 450, { ax: 0, o: o5 });
  T.sh.forEach((q, i) => { const o = show(AT.shuf[i] + 0.6, AT.hist - 0.3, 0.4), y = 590 + i * 110; q.n.textContent = pl(D.pairs[0].null[i]); q.n.style.fontSize = "72px"; put(q.s, RX, y, { ax: 0, o }); put(q.n, RX + 230, y, { ax: 0, o }); });
  // where the real count stands beside 1,000 shuffles
  D.pairs.forEach((p, i) => {
    const o = show(i ? AT.low - 0.6 : AT.hist, AT.next - 0.2), y = i ? 860 : 440, w = 700, max = 1700, X = (v) => RX + v / max * w; if (o <= 0) { ["t", "r", "l", "v"].forEach((k) => put(T.h[i][k], 0, 0, { o: 0 })); return; }
    const bins = new Array(68).fill(0); p.null.forEach((v) => { bins[Math.floor(v / 25)] += 1; }); const top = Math.max(...bins), up = mov(t, (i ? AT.low - 0.5 : AT.hist) + 0.2, 1.1);
    g.globalAlpha = o * 0.9; g.fillStyle = "#7f8b98"; bins.forEach((n, b) => { if (n) g.fillRect(X(b * 25) + 1, y - n / top * 150 * up, w / 68 - 2, n / top * 150 * up); }); g.globalAlpha = 1; line(g, RX, y, RX + w, y, "#4d535c", 2, o);
    const r = mov(t, i ? AT.low + 0.4 : AT.line, 0.7); line(g, X(p.real), y, X(p.real), y - 190 * r, GOLD, 5, o * r);
    const mid = p.null.reduce((a, b) => a + b, 0) / p.null.length; put(T.h[i].t, RX, y - 275, { ax: 0, o }); put(T.h[i].l, X(mid), y + 32, { o }); put(T.h[i].r, X(p.real) + 16, y - 178, { ax: 0, o: o * r }); put(T.h[i].v, RX + w, y - 275, { ax: 1, o: o * mov(t, i ? AT.low + 1.0 : AT.line + 1.6, 0.4) });
  });
  put(T.next, RX, 470, { ax: 0, o: show(AT.next + 0.4, AT.out) }); put(T.talk, RX, 570, { ax: 0, o: show(AT.talk, AT.out) });
}

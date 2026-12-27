// ================================ genes go together ===================================
// Narration c01 at 0.5
const PO = 19.3;
function buildPattern() {
  const Q = D.pattern; T.g = over(); T.n = lbl("call", "980 numbers per cell"); T.c = lbl("call", "One score for each pattern"); T.k = lbl("call", "PCA: each pattern is a component"); T.k.style.color = GOLD;
  T.gen = Q.genes.map((x) => lbl("mk", x)); T.of = ["Gut lining", "Plasma cells", "Fibroblasts"].map((x) => lbl("name", x)); T.sc = ["Score 1", "Score 2", "Score 3"].map((x) => lbl("name", x));
}
function pattern(t) {
  const Q = D.pattern, g = T.g, out = 1 - acc(t, PO, 0.4), u = t - 0.5; cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  const CW = 84, CH = 27, x0 = 470, y0 = 250, gap = 46, one = mov(u, 11.3, 1.6), on = [dec(u, 5.6, 0.6), dec(u, 8.2, 0.6), dec(u, 8.8, 0.6)], all = dec(u, 0.4, 0.8) * out; let col = 0;
  Q.sizes.forEach((n, s) => {
    const left = x0 + col * CW + s * gap, mid = left + n * CW / 2 - CW / 2, first = col;
    Q.cells.forEach(([k, v], r) => {
      const y = y0 + r * CH, mean = v.slice(first, first + n).reduce((a, b) => a + b, 0) / n;
      for (let c = 0; c < n; c++) { const x = L(left + c * CW, mid, one), own = Math.floor(r / 9) === s, val = L(v[first + c], mean, one) / 2.7, lit = own ? 1 : 1 - 0.55 * on[s] * (1 - one); g.globalAlpha = all; g.fillStyle = mix2("#1a212b", D.colors[D.types.indexOf(Q.names[s])], cl(val) * lit); g.fillRect(x, y, CW - 5, CH - 4); }
    });
    if (on[s] > 0 && s < 2) { g.globalAlpha = on[s] * all * (1 - one); g.strokeStyle = GOLD; g.lineWidth = 4; g.strokeRect(left - 8, y0 + s * 9 * CH - 7, n * CW + 11, 9 * CH + 10); g.globalAlpha = 1; }
    for (let c = 0; c < n; c++) put(T.gen[first + c], left + c * CW + CW / 2 - 2, y0 - 34, { o: all * (1 - one), s: 0.86 });
    put(T.sc[s], mid + CW / 2, y0 - 40, { o: all * dec(u, 12.6, 0.5) }); put(T.of[s], x0 - 40, y0 + (s * 9 + 4.5) * CH, { ax: 1, o: all }); col += n;
  });
  put(T.n, 960, 110, { o: all * (1 - acc(u, 10.8, 0.3)) }); put(T.c, 960, 110, { o: dec(u, 11.4, 0.5) * out * (1 - acc(u, 14.6, 0.3)) }); put(T.k, 960, 110, { o: dec(u, 15.0, 0.5) * out });
}
// ================================ the web ===================================
// Narration d01 at 0.5
const WO = 14.9;
function buildWeb() { T.g = over(); T.w = ["In the tissue", "Its 15 neighbors, by genes", "Everybody's: the web", "The map"].map((x) => lbl("call", x)); T.w[1].style.color = GOLD; }
function web(t) {
  const g = T.g, Q = D.web, n = Q.kind.length, out = 1 - acc(t, WO, 0.4), u = t - 0.5, S = 940, bx = 90, by = 70; cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  const seen = dec(u, 0.0, 0.7) * out, one = dec(u, 1.8, 0.5), every = mov(u, 8.4, 1.2), lay = mov(u, 11.2, 2.0), pos = (i) => { const hi = Math.max(...Q.map.filter((_, j) => j % 2)); return [bx + L(Q.at[2 * i], Q.map[2 * i], lay) * S / 1000, by + L(Q.at[2 * i + 1], Q.map[2 * i + 1] + (1000 - hi) / 2, lay) * S / 1000]; }, p = Q.kind.map((_, i) => pos(i));
  if (every > 0) { g.lineCap = "round"; g.lineWidth = 1; Q.near.forEach((row, i) => row.forEach((j) => { g.globalAlpha = seen * every * 0.30; g.strokeStyle = D.colors[Q.kind[i]]; g.beginPath(); g.moveTo(...p[i]); g.lineTo(...p[j]); g.stroke(); })); g.globalAlpha = 1; }
  Q.near[Q.one].forEach((j, k) => { const e = mov(u, 2.0 + k * 0.14, 0.5), a = p[Q.one], b = p[j]; line(g, a[0], a[1], L(a[0], b[0], e), L(a[1], b[1], e), GOLD, 3, e > 0 ? seen * (1 - lay) : 0); });
  const mine = new Set(Q.near[Q.one]); p.forEach(([x, y], i) => { const own = i === Q.one || mine.has(i), dim = own ? 1 : L(1, 0.35, one * (1 - every)); circle(g, x, y, i === Q.one ? 12 : 7, { fill: D.colors[Q.kind[i]], a: seen * dim }); if (i === Q.one) circle(g, x, y, 18, { stroke: GOLD, w: 4, a: seen * one }); });
  const tx = 1140, sh = (i, a, b) => put(T.w[i], tx, 540, { ax: 0, o: dec(u, a, 0.5) * (1 - acc(u, b, 0.3)) * out }); sh(0, 0.3, 1.5); sh(1, 1.9, 8.1); sh(2, 8.5, 12.4); sh(3, 12.8, 99);
}
// ================================ other settings ===================================
// Narration f01 f02 f03 at SV
const SV = [0.5, 14.45, 27.75], SO = 38.9;
function buildSettings() {
  T.g = over(); T.p = {}; ["n5", "s0", "n100", "md0", "md50"].forEach((k) => { T.p[k] = mapPic(k, 570); }); T.s = mapPic("s0", 860);
  T.head = ["Neighbors", "Minimum distance", "Seed"].map((x) => lbl("call", x)); T.v = [["5", "15", "100"], ["0", "0.1", "0.5"], ["0", "2"]].map((q) => q.map((x) => lbl("num", x))); T.v.flat().forEach((e) => { e.style.fontSize = "64px"; });
}
function settings(t) {
  const g = T.g, out = 1 - acc(t, SO, 0.4); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080); T.v.flat().concat(T.head).forEach((e) => put(e, 0, 0, { o: 0 }));
  const show = (a, b) => dec(t, a, 0.6) * (1 - acc(t, b, 0.35)) * out;
  const ringed = (name, x, y, size, a) => { const [fx, fy] = middle(D.maps[name]); circle(g, x + fx * size / 1000, y + fy * size / 1000, 0.052 * size, { stroke: GOLD, w: 4, a }); };
  const three = (h, keys, at, till) => keys.forEach((k, i) => { const a = show(at[i], till), x = 60 + i * 615, y = 260; if (a <= 0) return; g.globalAlpha = a; g.drawImage(T.p[k], x, y, 570, 570); g.globalAlpha = 1; ringed(k, x, y, 570, a); put(T.v[h][i], x + 285, 930, { o: a }); });
  put(T.head[0], 960, 140, { o: show(SV[0] + 5.6, SV[1] - 0.3) }); three(0, ["n5", "s0", "n100"], [SV[0] + 7.2, SV[0] + 2.2, SV[0] + 10.6], SV[1] - 0.3);
  put(T.head[1], 960, 140, { o: show(SV[1] + 0.1, SV[2] - 0.3) }); three(1, ["md0", "s0", "md50"], [SV[1] + 3.9, SV[1] + 0.3, SV[1] + 6.6], SV[2] - 0.3);
  const a = show(SV[2] + 0.1, 99), y = 180, e = mov(t, SV[2] + 3.7, 2.4); if (a <= 0) return; put(T.head[2], 960, 110, { o: a }); g.globalAlpha = a; g.drawImage(T.s, 60, y, 860, 860); g.globalAlpha = 1; ringed("s0", 60, y, 860, a);
  const p = D.maps.s0, q = D.maps.s2, k = 0.86, b = a * dec(t, SV[2] + 1.7, 0.6); g.globalAlpha = b; for (let i = 0; i < D.kind.length; i++) { g.fillStyle = D.colors[D.kind[i]]; g.fillRect(1000 + L(p[2 * i], q[2 * i], e) * k, y + L(p[2 * i + 1], q[2 * i + 1], e) * k, 1.4, 1.4); } g.globalAlpha = 1;
  const m = middle(p), r = middle(q); circle(g, 1000 + L(m[0], r[0], e) * k, y + L(m[1], r[1], e) * k, 45, { stroke: GOLD, w: 4, a: b });
  put(T.v[2][0], 120, 220, { o: a }); put(T.v[2][1], 1060, 220, { o: a * dec(t, SV[2] + 3.7, 0.5) });
}

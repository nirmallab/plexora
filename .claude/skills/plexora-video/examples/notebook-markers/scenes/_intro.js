// ================================ opening ===================================
// Narration a01-a06 at V (the take's own `voice`).
const V = [3.0, 13.8, 26.1, 41.4, 57.2, 73.0], END = 80.4;
const RX = 1080, DARK = "#1c2330", TAN = "#e0ab74";
const VIR = [[68, 1, 84], [59, 82, 139], [33, 145, 140], [94, 201, 98], [253, 231, 37]];
const vir = (v) => { const q = cl(v) * 4, i = Math.min(3, Math.floor(q)), e = q - i; return `rgb(${VIR[i].map((a, k) => Math.round(L(a, VIR[i + 1][k], e))).join(",")})`; };
const shade = (v) => (v > 0 ? vir(0.15 + 0.85 * v / D.top) : null);
const rgb = (c) => (c[0] === "#" ? hex(c) : c.match(/\d+/g).map(Number));
const mix2 = (a, b, e) => { if (e <= 0) return a; if (e >= 1) return b; const p = rgb(a), q = rgb(b); return `rgb(${p.map((v, i) => Math.round(L(v, q[i], e))).join(",")})`; };
const G = [{ gene: "KRT8", of: "cluster 8", x: 190 }, { gene: "FOS", of: "cluster 6", x: 1130 }];
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Find markers")}</div></div>`));
  T.g = over();
  T.n = D.colors.map((c, i) => lbl("num", String(i))); T.n.forEach((e) => { e.style.fontSize = "76px"; });
  T.q = lbl("call", "What is cluster 8?"); T.q.style.color = GOLD;
  T.m = [["High in cluster 8", "KRT8, brighter is more"], ["Low in everything else", ""], ["Its markers", "If you know the gene, you know the cell"]].map(([a, b]) => ({ a: lbl("call", a), b: lbl("name", b) })); T.m[2].a.style.color = GOLD;
  T.p = [lbl("call", "From cluster 8"), lbl("call", "From anywhere else"), lbl("call", "Which one has more KRT8?")];
  T.h = G.map((q) => ({ t: lbl("call", `${q.gene}, ${q.of}`), n: lbl("num", "") }));
  T.k = [["Its cell has more", GOLD], ["A tie, half", "#8a7440"], ["The other has more", "#3a4350"]].map(([a]) => lbl("name", a));
  T.a = lbl("call", "AUROC"); T.lo = lbl("name", "0.5 · a coin flip"); T.hi = lbl("name", "1 · perfect"); T.at = [lbl("name", "FOS"), lbl("name", "KRT8")];
  T.t = lbl("call", "975 of 980 genes pass"); T.tn = lbl("name", "Cluster 6, adjusted p below 0.05"); T.b = lbl("call", "The best of them: AUROC 0.54");
  T.f = [lbl("call", "How well does it set the cluster apart?"), lbl("call", "In patient after patient?")]; T.f.forEach((e) => { e.style.color = GOLD; });
}
function shape(g, i, x, y, size, col, a, ring) {      // one real cell, `size` px across, its middle at (x, y)
  if (a <= 0) return; const r = D.cells[i][0]; let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9; for (let q = 0; q < r.length; q += 2) { x0 = Math.min(x0, r[q]); x1 = Math.max(x1, r[q]); y0 = Math.min(y0, r[q + 1]); y1 = Math.max(y1, r[q + 1]); }
  const k = size / Math.max(x1 - x0, y1 - y0); g.save(); g.globalAlpha = a; g.beginPath(); for (let q = 0; q < r.length; q += 2) { const X = x + (r[q] - (x0 + x1) / 2) * k, Y = y + (r[q + 1] - (y0 + y1) / 2) * k; if (q) g.lineTo(X, Y); else g.moveTo(X, Y); } g.closePath();
  g.lineJoin = "round"; g.fillStyle = col; g.fill(); g.globalAlpha = a * (0.35 + 0.65 * ring); g.strokeStyle = ring > 0 ? mix2("#59626d", "#ffffff", ring) : "#59626d"; g.lineWidth = 3 + 5 * ring; g.stroke(); g.restore();
}
function intro(t) {
  const g = T.g, out = 1 - acc(t, END, 0.5), go = acc(t, 2.6, 0.5); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.5); put(T.ttl, 960, 510);
  const show = (a, b, d = 0.5) => dec(t, a, d) * (1 - acc(t, b, 0.35)) * out;
  // the tissue: gray cells, sorted into their clusters; then only 8; then KRT8
  const S = 900, bx = 90, by = 90, seen = dec(t, 2.9, 1.0) * (1 - mov(t, V[2] - 0.5, 0.6)), sort = mov(t, V[0] + 1.0, 1.6), only = mov(t, V[0] + 8.4, 0.7), gene = mov(t, V[1] + 1.9, 0.9);
  if (seen > 0) {
    const k = S / D.side; g.save(); g.beginPath(); g.roundRect(bx, by, S, S, 14); g.clip(); g.globalAlpha = seen; g.fillStyle = "#000"; g.fillRect(bx, by, S, S);
    D.cells.forEach(([r, c, v]) => {
      let col = mix2("#59626d", D.colors[c], sort); if (only > 0) col = mix2(col, c === 8 ? TAN : DARK, only); if (gene > 0) col = mix2(col, shade(v) || DARK, gene);
      g.beginPath(); for (let q = 0; q < r.length; q += 2) (q ? g.lineTo(bx + r[q] * k, by + r[q + 1] * k) : g.moveTo(bx + r[0] * k, by + r[1] * k)); g.closePath(); g.fillStyle = col; g.fill();
    }); g.restore();
  }
  T.n.forEach((e, i) => { const c = i % 4, r = Math.floor(i / 4), a = show(V[0] + 3.4 + i * 0.09, V[1] - 0.4) * (i === 8 ? 1 : L(1, 0.22, only)), x = RX + 60 + c * 180, y = 300 + r * 130; circle(g, x - 40, y + 2, 15, { fill: D.colors[i], a }); put(e, x, y, { ax: 0, o: a }); });
  put(T.q, RX, 790, { ax: 0, o: show(V[0] + 8.4, V[1] - 0.4) });
  T.m.forEach((q, i) => { const a = V[1] + [3.2, 5.0, 7.0][i], y = 330 + i * 190; put(q.a, RX, y, { ax: 0, o: show(a, V[2] - 0.5) }); put(q.b, RX, y + 66, { ax: 0, o: show(a + [0.3, 0, 2.0][i], V[2] - 0.5) }); });
  // four pairs of cells: one of the cluster, one from anywhere else; the one with more KRT8 is ringed
  const P0 = V[2] + 1.6, step = [0, 5.4, 6.3, 7.0], gone = V[2] + 9.2, pr = show(P0, gone);
  put(T.p[0], 640, 250, { o: show(P0 + 0.1, gone) }); put(T.p[1], 1280, 250, { o: show(P0 + 1.4, gone) }); put(T.p[2], 960, 900, { o: show(P0 + 2.8, gone) });
  D.show.forEach(([a, b], i) => {
    const s = P0 + step[i], e = i < 3 ? P0 + step[i + 1] - 0.15 : gone, o = pr * dec(t, s, 0.35) * (1 - acc(t, e - 0.1, 0.2)), va = D.cells[a][2], vb = D.cells[b][2], w = mov(t, s + (i ? 0.25 : 3.9), 0.35);
    shape(g, a, 640, 560, 330, shade(va) || DARK, o, va > vb ? w : 0); shape(g, b, 1280, 560, 330, shade(vb) || DARK, i ? o : pr * dec(t, s + 1.4, 0.35) * (1 - acc(t, e - 0.1, 0.2)), vb > va ? w : 0);
  });
  // a hundred pairs: gold, the cluster's cell has more; dark gold, a tie; gray, the other has more
  const COLS = [GOLD, "#8a7440", "#3a4350"], F0 = [V[2] + 9.8, V[3] + 3.0], F1 = [2.4, 2.8], up = show(V[2] + 9.4, V[3] + 9.0), dn = V[4] - 0.4;
  const left = 1 - mov(t, V[3] + 9.0, 0.7);
  G.forEach((q, j) => {
    const w = D.pairs[q.gene], on = j ? show(V[3] + 0.4, V[3] + 9.0) : up, fill = cl((t - F0[j]) / F1[j]) * 100; if (on <= 0) { [T.h[j].t, T.h[j].n].forEach((e) => put(e, 0, 0, { o: 0 })); return; }
    let sum = 0; for (let i = 0; i < 100; i++) { const c = i % 10, r = Math.floor(i / 10), a = cl(fill - i); if (a > 0) sum += w[i] * (a >= 1 ? 1 : 0); g.globalAlpha = on; g.fillStyle = a > 0 ? COLS[w[i] === 1 ? 0 : w[i] === 0.5 ? 1 : 2] : "#151a21"; g.beginPath(); g.roundRect(q.x + c * 52, 330 + r * 52, 44, 44, 7); g.fill(); } g.globalAlpha = 1;
    put(T.h[j].t, q.x, 176, { ax: 0, o: on }); 
    T.h[j].n.textContent = `${Math.round(sum)} of ${Math.min(100, Math.ceil(fill))}`; T.h[j].n.style.fontSize = "56px"; T.h[j].n.style.color = GOLD; put(T.h[j].n, q.x, 258, { ax: 0, o: on * dec(t, F0[j], 0.3) });
  });
  T.k.forEach((e, i) => { const x = [190, 640, 960][i] + 0, a = [show(V[2] + 10.0, V[3] + 9.0), show(V[3] + 2.9, V[3] + 9.0), show(V[2] + 10.0, V[3] + 9.0)][i]; g.globalAlpha = a; g.fillStyle = COLS[i]; g.beginPath(); g.roundRect(x, 928, 28, 28, 6); g.fill(); g.globalAlpha = 1; put(e, x + 44, 942, { ax: 0, o: a }); });
  // the same two on one line, from a coin flip to perfect
  const w4 = show(V[3] + 9.3, dn), gx = 460, gw = 1000, gy = 600, X = (v) => gx + gw * (v - 0.5) / 0.5, ex = mov(t, V[3] + 10.4, 1.0);
  put(T.a, 960, 360, { o: w4 }); line(g, gx, gy, gx + gw, gy, "#59626d", 8, w4); put(T.lo, gx, gy + 60, { o: w4 * dec(t, V[3] + 11.8, 0.4) }); put(T.hi, gx + gw, gy + 60, { o: w4 * dec(t, V[3] + 13.8, 0.4) });
  [["FOS", 0.54], ["KRT8", 0.93]].forEach(([, v], i) => { const x = X(L(0.5, v, ex)); circle(g, x, gy, 17, { fill: GOLD, a: w4 }); put(T.at[i], x, gy - 52, { o: w4 * mov(t, V[3] + 11.0, 0.4) }); });
  // 980 genes: 975 of them pass
  const w5 = show(V[4] + 0.6, V[5] - 0.5), fill = (t - V[4] - 8.4) / 2.4;
  if (w5 > 0) for (let i = 0; i < 980; i++) { const c = i % 49, r = Math.floor(i / 49), on = i < 975 && cl(fill * 1.2 - i / 980) > 0; circle(g, 240 + c * 30, 330 + r * 26, 9, on ? { fill: "#5ec962", a: w5 } : { fill: "#59626d", a: w5 * 0.7 }); }
  put(T.t, 225, 150, { ax: 0, o: show(V[4] + 8.4, V[5] - 0.5) }); put(T.tn, 225, 214, { ax: 0, o: show(V[4] + 8.8, V[5] - 0.5) }); put(T.b, 225, 930, { ax: 0, o: show(V[4] + 13.3, V[5] - 0.5) });
  T.f.forEach((e, i) => put(e, 960, 480 + i * 120, { o: show(V[5] + [1.6, 4.2][i], END) }));
}

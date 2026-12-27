// ================================ opening ===================================
// Narration a01-a07 at V (the take's own `voice`).
const V = [3.0, 13.2, 23.0, 28.6, 40.8, 52.2, 68.0], END = 76.2;
const F = D.focal, RX = 1080, EPI = "#5b8dd6", DARK = "#1c2330";
const VIR = [[68, 1, 84], [59, 82, 139], [33, 145, 140], [94, 201, 98], [253, 231, 37]];
const vir = (v) => { const q = cl(v) * 4, i = Math.min(3, Math.floor(q)), e = q - i; return `rgb(${VIR[i].map((a, k) => Math.round(L(a, VIR[i + 1][k], e))).join(",")})`; };
const shade = (n, gene) => (n > 0 ? vir(0.22 + 0.78 * Math.log1p(n) / Math.log1p(D.top[gene])) : null);
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Spatially variable genes")}</div></div>`));
  T.g = over();
  T.p = [["PSAP", D.mean.PSAP], ["KRT20", D.mean.KRT20]].map(([g, m]) => ({ a: lbl("call", g), b: lbl("name", `${m.toFixed(1)} copies per cell`) }));
  T.w = [lbl("call", "Everywhere"), lbl("call", "In one place")]; T.w.forEach((e) => { e.style.color = GOLD; });
  T.c = [["The wall of a healthy colon", "One of nine people in this study"], [`<span style="color:${EPI}">Crypts</span>`, "Little wells that line the gut"], ["KRT20", "On at the top, where the wells open"]].map(([a, b]) => ({ a: lbl("call", a), b: lbl("name", b) }));
  T.n = lbl("big", "980 genes"); T.q = lbl("call", "Which ones have a place?");
  T.s = [lbl("call", "One cell"), lbl("call", "Its 6 nearest neighbors"), lbl("call", "Do they carry as much?")]; T.sn = lbl("name", "The number is copies of KRT20");
  T.k = [F.i, ...F.near].map((i) => lbl("cl", String(D.cells[i][1])));
  T.m = lbl("call", "Moran's I"); T.m1 = lbl("name", "1 · neighbors agree"); T.m0 = lbl("name", "0 · no pattern"); T.v = lbl("num", ""); T.ml = [lbl("name", "KRT20, as it is"), lbl("name", "KRT20, cells shuffled")];
  T.t = [lbl("call", "961 of 980 genes pass"), lbl("call", "19 of 19 control probes pass too")]; T.tn = [lbl("name", "One patient, 49,232 cells, adjusted p below 0.05"), lbl("name", "They match no gene")];
  T.f = [lbl("call", "Stronger than the controls?"), lbl("call", "In patient after patient?")]; T.x = lbl("call", "Which genes pass?");
}
// the window, its left top corner at (x, y), `s` px wide; paint(cell, i) gives [color, alpha]
function tissue(g, x, y, s, alpha, paint, { z = 1, fx = D.side / 2, fy = D.side / 2 } = {}) {
  if (alpha <= 0) return; const k = s / D.side * z, X = (v) => x + s / 2 + (v - fx) * k, Y = (v) => y + s / 2 + (v - fy) * k;
  g.save(); g.beginPath(); g.roundRect(x, y, s, s, 14); g.clip(); g.globalAlpha = alpha; g.fillStyle = "#000"; g.fillRect(x, y, s, s);
  D.cells.forEach((c, i) => {
    const r = c[0], px = X(r[0]), py = Y(r[1]); if (px < x - 200 || px > x + s + 200 || py < y - 200 || py > y + s + 200) return;
    const [col, a] = paint(c, i); if (a <= 0.004) return;
    g.beginPath(); for (let q = 0; q < r.length; q += 2) (q ? g.lineTo(X(r[q]), Y(r[q + 1])) : g.moveTo(px, py)); g.closePath();
    g.globalAlpha = alpha * a; g.fillStyle = col; g.fill(); if (z > 2) { g.strokeStyle = "#0b0d10"; g.lineWidth = 2; g.stroke(); }
  });
  g.restore(); return [X, Y];
}
const gene = (n, name, on) => { const c = shade(n, name); return c ? [c, L(0.5, 1, on) * L(0.0, 1, on) + 0.35 * (1 - on)] : [DARK, 0.9]; };
function intro(t) {
  const g = T.g, out = 1 - acc(t, END, 0.5), go = acc(t, 2.6, 0.5); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.5); put(T.ttl, 960, 510);
  const show = (a, b, d = 0.5) => dec(t, a, d) * (1 - acc(t, b, 0.35)) * out;
  // two genes, side by side; then KRT20 alone, on the left
  const two = dec(t, 2.9, 1.0), lit = mov(t, V[0] + 0.4, 1.2), mv = mov(t, V[1] - 0.6, 1.0), S = 800;
  const paint = (name, k) => (c) => { const col = shade(c[k], name); return col ? [lit < 1 ? mix2(DARK, col, lit) : col, 1] : [DARK, 0.9]; };
  if (mv < 1) {
    tissue(g, L(110, -300, mv), 90, S, two * (1 - mv) * L(1, 0.45, mov(t, V[0] + 7.6, 0.5)), paint("PSAP", 2));
  }
  put(T.p[0].a, 110, 935, { ax: 0, o: show(V[0] + 0.6, V[1] - 0.5) }); put(T.p[0].b, 110, 1000, { ax: 0, o: show(V[0] + 2.4, V[1] - 0.5) }); put(T.p[1].a, 1010, 935, { ax: 0, o: show(V[0] + 0.9, V[1] - 0.5) }); put(T.p[1].b, 1010, 1000, { ax: 0, o: show(V[0] + 2.4, V[1] - 0.5) });
  put(T.w[0], 910, 935, { ax: 1, o: show(V[0] + 5.6, V[1] - 0.5) }); put(T.w[1], 1810, 935, { ax: 1, o: show(V[0] + 7.6, V[1] - 0.5) });
  // KRT20: with the crypts drawn blue in the middle of a02, the neighbors of one cell in a04, shuffled in a05
  const seen = two * (1 - mov(t, V[5] - 0.5, 0.6)) * out * (1 - 0.75 * (mov(t, V[2] - 0.2, 0.6) * (1 - mov(t, V[3] - 0.5, 0.7))));
  const blue = mov(t, V[1] + 3.2, 0.7) * (1 - mov(t, V[1] + 5.4, 0.7)), zin = mov(t, V[3] + 1.6, 1.6) * (1 - mov(t, V[4] - 0.7, 1.4)), one = mov(t, V[3] + 2.6, 0.5) * zin, near = mov(t, V[3] + 4.4, 0.7) * zin;
  const mixd = mov(t, V[4] + 5.0, 1.2), bx = L(1010, 90, mv), by = 90, bs = L(S, 900, mv), z = L(1, 7.5, zin);
  const isNear = T.near || (T.near = new Set(F.near));
  const P = tissue(g, bx, by, bs, seen, (c, i) => {
    let col = shade(c[1], "KRT20"), a = col ? 1 : 0.9; col = col || DARK; if (lit < 1) col = mix2(DARK, col, lit);
    if (blue > 0) { col = c[3] ? mix2(col, EPI, blue) : mix2(col, DARK, blue); }
    if (mixd > 0) { const n = D.cells[D.shuffled[i]][1], q = shade(n, "KRT20") || DARK; col = mix2(col, q, mixd); a = 1; }
    if (near > 0 && i !== F.i && !isNear.has(i)) a *= L(1, 0.3, near);
    return [col, a];
  }, { z, fx: L(D.side / 2, F.x, zin), fy: L(D.side / 2, F.y, zin) });
  if (P && one > 0) {
    const [X, Y] = P, mid = (i) => { const r = D.cells[i][0]; let x = 0, y = 0; for (let k = 0; k < r.length; k += 2) { x += r[k]; y += r[k + 1]; } return [X(2 * x / r.length), Y(2 * y / r.length)]; };
    const c0 = mid(F.i); g.save(); g.beginPath(); g.roundRect(bx, by, bs, bs, 14); g.clip();
    F.near.forEach((i) => { const q = mid(i); line(g, c0[0], c0[1], L(c0[0], q[0], near), L(c0[1], q[1], near), "#ffffff", 3, near * 0.85); });
    [F.i, ...F.near].forEach((i, k) => { const q = mid(i), a = k ? near : one; circle(g, q[0], q[1], 25, { fill: "rgba(5,6,7,0.82)", stroke: k ? "#ffffff" : GOLD, w: k ? 2 : 4, a }); }); g.restore();
    [F.i, ...F.near].forEach((i, k) => { const q = mid(i); put(T.k[k], q[0], q[1], { o: (k ? near : one) * out }); });
  } else T.k.forEach((e) => put(e, 0, 0, { o: 0 }));
  T.c.forEach((q, i) => { const a = V[1] + [0.6, 3.2, 6.0][i], y = 300 + i * 190; put(q.a, RX, y, { ax: 0, o: show(a, V[2] - 0.4) }); put(q.b, RX, y + 66, { ax: 0, o: show(a + 0.4, V[2] - 0.4) }); });
  put(T.n, RX, 470, { ax: 0, o: show(V[2] + 1.2, V[3] - 0.1) }); put(T.q, RX, 600, { ax: 0, o: show(V[2] + 3.2, V[3] - 0.1) });
  T.s.forEach((e, i) => put(e, RX, 360 + i * 110, { ax: 0, o: show(V[3] + [4.6, 6.2, 8.2][i], V[4] - 0.4) })); put(T.sn, RX, 690, { ax: 0, o: show(V[3] + 8.8, V[4] - 0.4) });
  // the score: from 0 to 1, KRT20 on it, then the same cells shuffled
  const w5 = show(V[4] + 1.0, V[5] - 0.5), gx = 1100, gw = 660, gy = 620, val = L(0, 0.55, mov(t, V[4] + 1.6, 1.6)) * (1 - mixd);
  put(T.m, gx, 330, { ax: 0, o: w5 }); T.v.textContent = val.toFixed(2); put(T.v, gx, 460, { ax: 0, o: w5 }); put(T.ml[0], gx, 550, { ax: 0, o: w5 * (1 - mixd) }); put(T.ml[1], gx, 550, { ax: 0, o: w5 * mixd });
  line(g, gx, gy, gx + gw, gy, "#59626d", 8, w5); line(g, gx, gy, gx + gw * Math.max(0.001, val), gy, GOLD, 8, w5); circle(g, gx + gw * val, gy, 15, { fill: GOLD, a: w5 });
  put(T.m0, gx, 672, { ax: 0, o: w5 }); put(T.m1, gx + gw, 672, { ax: 1, o: w5 });
  // the test: 980 genes, 961 of them pass; 19 control probes, and they pass as well
  const o6 = V[6] - 0.5, w6 = show(V[5] + 0.4, o6), w7 = show(V[5] + 9.4, o6), fill = (t - V[5] - 3.6) / 2.2;
  if (w6 > 0) for (let i = 0; i < 980; i++) { const c = i % 49, r = Math.floor(i / 49), on = i < 961 && cl(fill * 1.2 - i / 980) > 0; circle(g, 240 + c * 30, 250 + r * 26, 9, on ? { fill: "#5ec962", a: w6 } : { fill: "#59626d", a: w6 * 0.7 }); }
  put(T.t[0], 225, 130, { ax: 0, o: show(V[5] + 3.8, o6) }); put(T.tn[0], 225, 190, { ax: 0, o: show(V[5] + 4.4, o6) });
  if (w7 > 0) for (let i = 0; i < 19; i++) circle(g, 240 + i * 30, 955, 9, { fill: cl((t - V[5] - 9.6) / 0.8 * 1.2 - i / 19) > 0 ? RED : "#59626d", a: w7 });
  put(T.t[1], 225, 885, { ax: 0, o: w7 }); put(T.tn[1], 850, 955, { ax: 0, o: show(V[5] + 12.0, o6) });
  // what to ask in its place
  const x7 = show(V[6] + 0.3, END); put(T.x, 960, 390, { o: x7 * L(1, 0.4, mov(t, V[6] + 1.9, 0.4)) }); if (x7 > 0) { const w = T.x.offsetWidth / 2 + 16; line(g, 960 - w, 394, 960 - w + 2 * w * Math.max(0.001, mov(t, V[6] + 1.6, 0.5)), 394, RED, 5, x7 * cl((t - V[6] - 1.6) * 8)); }
  T.f.forEach((e, i) => { e.style.color = GOLD; put(e, 960, 540 + i * 110, { o: show(V[6] + [2.4, 5.0][i], END) }); });
}
const rgb = (c) => (c[0] === "#" ? hex(c) : c.match(/\d+/g).map(Number));
const mix2 = (a, b, e) => { if (e <= 0) return a; if (e >= 1) return b; const p = rgb(a), q = rgb(b); return `rgb(${p.map((v, i) => Math.round(L(v, q[i], e))).join(",")})`; };

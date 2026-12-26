// ================================ opening ===================================
// Narration a01-a07 at V (the take's own `voice`). The tissue (all of CRC_16) stands on the left; what is said of it is on the right.
const V = [3.1, 12.0, 23.2, 33.4, 45.0, 57.6, 69.8], END = 79.2;
const BOX = { x: 110, y: 90, s: 900 }, RX = 1100, C = D.cells, EP = D.kinds.indexOf("Epithelial"), MA = D.kinds.indexOf("Macrophage");
const TUMOR = "#f1f3f6", NEAR = "#ff5a47", FARC = "#4a97ff", MACC = "#3ddc91", um = (v) => `${Math.round(v * D.um)} µm`;
// how far a cell is, as the page draws it: red near, blue far
const ofFar = (d) => { const e = cl(d / D.far); return e < 0.5 ? mix(NEAR, "#b58bd0", e * 2) : mix("#b58bd0", FARC, e * 2 - 1); };
// PD-L1, dim to bright
const VAL = C.filter((c) => c[0] === MA && c[3] <= D.far).map((c) => c[4]).sort((a, b) => a - b), V0 = VAL[Math.floor(VAL.length * 0.03)], V1 = VAL[Math.floor(VAL.length * 0.97)];
const lit = (v) => cl((v - V0) / (V1 - V0)), ofVal = (v) => { const e = lit(v); return e < 0.5 ? mix("#24405a", "#1fa187", e * 2) : mix("#1fa187", "#f4e61e", e * 2 - 1); };
const FARCOL = C.map((c) => (c[0] === EP ? TUMOR : ofFar(c[3]))), VALCOL = C.map((c) => ofVal(c[4])), MACS = C.map((c, i) => [c, i]).filter(([c]) => c[0] === MA && c[3] <= D.far).map(([, i]) => i);
// a few cells whose way to the tumor is drawn: spread over the picture, some near and some far
const SHOW = (() => { const got = []; [240, 170, 110, 60].forEach((want) => { let best = null; C.forEach((c, i) => { if (c[0] === EP || Math.min(c[1], c[2], D.side - c[1], D.side - c[2]) < 220) return; if (got.some((j) => Math.hypot(C[j][1] - c[1], C[j][2] - c[2]) < 480)) return; const s = Math.abs(c[3] - want); if (!best || s < best[0]) best = [s, i]; }); if (best) got.push(best[1]); }); return got; })();
const PLOT = { x: 1140, y: 250, w: 640, h: 520 }, PX = (d) => PLOT.x + d / D.far * PLOT.w, PY = (v) => PLOT.y + PLOT.h - cl((v - V0 + 0.15) / (V1 - V0 + 0.45)) * PLOT.h;
const SC = { x: 1140, w: 640, y: 560 }, SX = (v) => SC.x + (v + 1) / 2 * SC.w;
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Distance gradients")}</div></div>`));
  T.p = ["nuc", "pdl1"].map((n) => { const e = pic(BOX.s, BOX.s, n); e.style.borderRadius = "14px"; return e; }); T.p[1].style.background = "transparent"; T.p[1].style.mixBlendMode = "screen";
  T.g = over();
  const dot = (c) => `<span style="display:inline-block;width:22px;height:22px;border-radius:11px;background:${c};margin-right:18px;vertical-align:-1px"></span>`;
  T.start = lbl("call", "Start at the edge."); T.walk = lbl("call", "Walk outward."); T.ask = lbl("call gold", "What changes?");
  T.k1 = lbl("name", dot(TUMOR) + "Tumor cell"); T.k2 = lbl("name", `<span style="display:inline-block;width:300px;height:18px;border-radius:9px;background:linear-gradient(90deg,${NEAR},#b58bd0,${FARC});margin-right:18px;vertical-align:0"></span>`);
  T.k2a = lbl("sub", "0"); T.k2b = lbl("sub", um(D.far)); T.k2c = lbl("name", "Distance to the nearest tumor cell");
  T.lens = SHOW.map((i) => lbl("mk", um(C[i][3]))); T.lens.forEach((e) => { e.style.cssText += ";font-size:28px;font-weight:600;color:#fff;text-shadow:0 0 6px #000,0 0 6px #000,0 0 3px #000"; });
  T.pd = lbl("call", `<span style="color:${MACC}">PD-L1</span>`); T.pds = lbl("name", "Tells T cells to hold back"); T.q = lbl("call", "More of it near the tumor?"); T.mk = lbl("name", `<span style="display:inline-block;width:20px;height:20px;border-radius:11px;box-shadow:inset 0 0 0 3px #fff;margin-right:18px;vertical-align:-1px"></span>Macrophage`);
  T.ax = lbl("sub", "Beside the tumor"); T.ax2 = lbl("sub", `${um(D.far)} away`); T.ay = lbl("name", "PD-L1 in each macrophage"); T.n = lbl("sub", `${MACS.length} macrophages in this image`);
  T.tr = lbl("name", "Trend in this image"); T.rho = lbl("big gold", D.rho.toFixed(2).replace("-", "−")); T.sc = [["−1", "falls all the way"], ["0", "no steady change"], ["+1", "rises all the way"]].map(([a, b]) => ({ a: lbl("name", a), b: lbl("sub", b) }));
  const down = D.patients.filter((v) => v < 0).length; T.pt = lbl("call", `${down} of ${D.patients.length} patients go down`); T.pts = lbl("name", "Each dot is one patient");
  T.vs = [["Spatial distance", "Where do cells sit?"], ["Distance gradients", "How do they change, depending on where they sit?"]].map(([a, b], i) => { const s = lbl("name", a), n = lbl("call", b); s.style.color = i ? GOLD : GREY; n.style.fontSize = i ? "44px" : "44px"; n.style.whiteSpace = "normal"; n.style.width = "720px"; return { s, n }; });
}
function cellPath(g, c) { g.beginPath(); for (let i = 5; i < c.length; i += 2) (i === 5 ? g.moveTo(c[i], c[i + 1]) : g.lineTo(c[i], c[i + 1])); g.closePath(); }
const hash = (i) => { const v = Math.sin(i * 127.1 + 11.7) * 43758.5453; return v - Math.floor(v); };
function intro(t) {
  const g = T.g, out = 1 - acc(t, END, 0.5), go = acc(t, 2.7, 0.5); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.6); put(T.ttl, 960, 510);
  const show = (a, b, d = 0.5) => dec(t, a, d) * (1 - acc(t, b, 0.35)) * out, span = (a, b, d = 0.7) => mov(t, a, d) * (1 - mov(t, b, d));
  const z = BOX.s / D.side, sx = (x) => BOX.x + x * z, sy = (y) => BOX.y + y * z, on = dec(t, 3.15, 1.1) * out;
  const walk = cl((t - 5.6) / 4.6), reach = walk * D.far, dist = mov(t, V[1] + 3.0, 1.4), only = mov(t, V[2] + 5.0, 1.0), stain = span(V[2] + 0.4, V[3] - 0.2, 1.0), val = mov(t, V[3] - 0.3, 0.9);
  T.p.forEach((e, k) => put(e, BOX.x, BOX.y, { ax: 0, ay: 0, o: stain * out * (k ? 1 : 0.8) }));
  g.save(); g.beginPath(); g.roundRect(BOX.x, BOX.y, BOX.s, BOX.s, 14); g.clip(); if (stain < 1) { g.globalAlpha = on * (1 - stain); g.fillStyle = "#0a0d11"; g.fillRect(BOX.x, BOX.y, BOX.s, BOX.s); }
  g.save(); g.translate(BOX.x, BOX.y); g.scale(z, z);
  C.forEach((c, i) => {
    const ep = c[0] === EP, ma = c[0] === MA; cellPath(g, c);
    let a = ep ? 0.95 : 0.34, col = ep ? TUMOR : "#5b6570";
    if (!ep) {
      const lift = t < V[1] ? cl(1 - Math.abs(c[3] - reach) / 34) * (walk > 0 && walk < 1 ? 1 : 0) : 0; if (lift > 0) { col = mix("#5b6570", GOLD, lift); a = L(a, 1, lift); }
      if (dist > 0) { const e = cl(dist * 1.7 - cl(c[3] / D.far) * 0.7); col = mix(col, FARCOL[i], e); a = L(a, 0.92, e); }
      if (val > 0 && ma) { col = mix(FARCOL[i], VALCOL[i], val); a = c[3] <= D.far ? 0.95 : 0.2; }
      if (only > 0 && !ma) a = L(a, 0.07, only);
    } else if (only > 0) a = L(a, val > 0 ? 0.55 : 0.5, only);
    a *= 1 - stain * (ma ? 1 : 0.97) * 0.97; g.globalAlpha = on * a; g.fillStyle = col; g.fill();
    if (stain > 0 && ma) { g.globalAlpha = on * stain * mov(t, V[2] + 4.6, 0.8); g.strokeStyle = "#ffffff"; g.lineWidth = 1.5 / z; g.stroke(); }
  });
  // the line of equal distance, walking outward
  if (walk > 0 && t < V[1] + 1) {
    const lv = Object.keys(D.rings).map(Number), k = Math.min(lv.length - 1, Math.max(0, reach / 20 - 1)), a = (1 - mov(t, V[1] - 0.2, 0.8)) * on;
    lv.forEach((v, i) => { const w = Math.max(0, 1 - Math.abs(i - k)) + (i < k ? 0.16 : 0); if (w <= 0) return; g.globalAlpha = Math.min(1, w) * a; g.strokeStyle = GOLD; g.lineWidth = (w > 0.3 ? 2.6 : 1.2) / z;
      D.rings[v].forEach((p) => { g.beginPath(); for (let j = 0; j < p.length; j += 2) (j ? g.lineTo(p[j], p[j + 1]) : g.moveTo(p[0], p[1])); g.stroke(); }); });
  }
  g.restore();
  // some cells, each to its nearest tumor cell
  SHOW.forEach((i, k) => { const at = V[1] + 4.0 + k * 0.5, o = span(at, V[2] - 0.3, 0.6) * out, e = mov(t, at, 0.7), c = C[i], q = C[D.tumor[i]]; if (o <= 0) { put(T.lens[k], 0, 0, { o: 0 }); return; }
    line(g, sx(c[1]), sy(c[2]), L(sx(c[1]), sx(q[1]), e), L(sy(c[2]), sy(q[2]), e), "#000", 8, o * 0.7); line(g, sx(c[1]), sy(c[2]), L(sx(c[1]), sx(q[1]), e), L(sy(c[2]), sy(q[2]), e), "#fff", 4, o); circle(g, sx(c[1]), sy(c[2]), 9, { fill: "#fff", stroke: "#000", w: 2, a: o });
    put(T.lens[k], sx(c[1]) + 16, sy(c[2]) - 22, { ax: 0, o }); });
  g.restore();
  // the macrophages leave the tissue for the plot, in order of their distance
  const plot = show(V[3] + 0.6, V[5] + 6.2), P = PLOT; if (plot > 0) {
    line(g, P.x, P.y, P.x, P.y + P.h, "#4d535c", 2, plot); line(g, P.x, P.y + P.h, P.x + P.w, P.y + P.h, "#4d535c", 2, plot);
    const small = mov(t, V[4], 0.8);
    MACS.forEach((i) => { const c = C[i], at = V[3] + 1.0 + c[3] / D.far * 2.6 + hash(i) * 0.5, e = mov(t, at, 1.1); if (e <= 0) return; const x = L(sx(c[1]), PX(c[3]), e), y = L(sy(c[2]), PY(c[4]), e) - Math.sin(e * Math.PI) * 60; circle(g, x, y, L(4, 5, e), { fill: VALCOL[i], a: plot * L(0.95, 0.42, small) }); });
    const dr = mov(t, V[3] + 6.4, 1.6), pts = D.curve.map(([d, v]) => [PX(d), PY(v)]); if (dr > 0) { g.save(); g.beginPath(); g.rect(P.x, P.y - 40, P.w * dr, P.h + 80); g.clip(); pts.slice(1).forEach((q, i) => line(g, ...pts[i], ...q, "#fff", 7, plot)); g.restore(); }
  }
  put(T.ay, P.x, P.y - 46, { ax: 0, o: plot * (1 - mov(t, V[5] - 0.2, 0.4)) }); put(T.ax, P.x, P.y + P.h + 30, { ax: 0, o: plot }); put(T.ax2, P.x + P.w, P.y + P.h + 30, { ax: 1, o: plot }); put(T.n, P.x, P.y + P.h + 74, { ax: 0, o: plot * (1 - mov(t, V[4] - 0.4, 0.4)) });
  // the trend on its own scale, then every patient's
  const scale = show(V[4] + 3.0, V[6] - 0.3), move = mov(t, V[5] + 6.3, 0.9), Y = L(940, 660, move);
  if (scale > 0) { line(g, SX(-1), Y, SX(1), Y, "#6b7078", 3, scale); [-1, 0, 1].forEach((v) => line(g, SX(v), Y - 12, SX(v), Y + 12, "#9aa4ae", 3, scale));
    const me = mov(t, V[5] + 0.1, 0.9) * scale; circle(g, SX(L(0, D.image, mov(t, V[5] + 0.1, 0.9))), Y, 13, { fill: GOLD, stroke: "#050607", w: 3, a: me * (1 - move) });
    // beside each other where they meet
    const put_ = []; D.patients.forEach((v, i) => { let k = 0; while (put_.some(([u, j]) => j === k && Math.abs(SX(u) - SX(v)) < 23)) k += 1; put_.push([v, k]); const e = dec(t, V[5] + 6.9 + i * 0.05, 0.5); circle(g, SX(v), Y - 34 - k * 24 - (1 - e) * 30, 10, { fill: v < 0 ? NEAR : FARC, a: e * scale }); }); }
  T.sc.forEach((q, i) => { const x = SX(i - 1), o = dec(t, V[4] + [3.2, 8.2, 5.8][i], 0.5) * scale; put(q.a, x, Y + 40, { o }); put(q.b, x, Y + 78, { ax: [0.35, 0.5, 0.65][i], o }); });
  const pr = show(V[5] + 6.8, V[6] - 0.3); put(T.pts, SC.x, 320, { ax: 0, o: pr }); put(T.pt, SC.x, 250, { ax: 0, o: show(V[5] + 8.6, V[6] - 0.3) });
  put(T.tr, P.x + P.w, 150, { ax: 1, o: show(V[5] + 0.1, V[5] + 6.1) }); put(T.rho, P.x + P.w, 240, { ax: 1, o: show(V[5] + 0.4, V[5] + 6.1), s: 1 });
  // the words
  put(T.start, RX, 400, { ax: 0, o: show(V[0] + 2.4, V[1] - 0.3) }); put(T.walk, RX, 500, { ax: 0, o: show(V[0] + 4.7, V[1] - 0.3) }); put(T.ask, RX, 600, { ax: 0, o: show(V[0] + 6.0, V[1] - 0.3) });
  put(T.k1, RX, 420, { ax: 0, o: show(V[1] + 1.4, V[2] - 0.2) }); const kd = show(V[1] + 3.4, V[2] - 0.2); put(T.k2c, RX, 520, { ax: 0, o: kd }); put(T.k2, RX, 574, { ax: 0, o: kd }); put(T.k2a, RX, 616, { ax: 0, o: kd }); put(T.k2b, RX + 300, 616, { ax: 1, o: kd });
  put(T.pd, RX, 380, { ax: 0, o: show(V[2] + 1.0, V[3] - 0.2) }); put(T.pds, RX, 450, { ax: 0, o: show(V[2] + 2.0, V[3] - 0.2) }); put(T.mk, RX, 560, { ax: 0, o: show(V[2] + 4.7, V[3] - 0.2) }); put(T.q, RX, 650, { ax: 0, o: show(V[2] + 6.2, V[3] - 0.2) });
  T.vs.forEach((q, i) => { const o = show(V[6] + [0.6, 4.2][i], END), y = 390 + i * 230; put(q.s, RX, y, { ax: 0, o }); put(q.n, RX, y + 34, { ax: 0, ay: 0, o }); });
}

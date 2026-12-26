// ================================ opening ===================================
// Narration a01-a07 at V (the take's own `voice`). The tissue is on the left; what is said of it is on the right.
const V = [3.0, 13.6, 25.6, 30.4, 41.6, 49.6, 62.8], END = 79.6;
const BOX = { x: 90, y: 90, s: 900 }, RX = 1080, F = D.focal, Z0 = BOX.s / D.side;
const ORANGE = "#ff8a3c", OUTER = "#4aa3ff", TUMOR = "#5b8dd6", CD8 = "#ff4b4b", PALE_IN = "#f2c6a0", PALE_OUT = "#c3d3df";
const ZCOL = [PALE_IN, ORANGE, OUTER, PALE_OUT], ZNAME = ["Inside", "Inner edge", "Outer edge", "Outside"];
const swatch = (c) => `<span style="display:inline-block;width:22px;height:22px;border-radius:11px;background:${c};margin-right:20px;vertical-align:-2px"></span>`;
const key = (c, a, b) => ({ a: lbl("call", swatch(c) + a), b: lbl("name", b) });
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("The edge of a tumor")}</div></div>`));
  T.g = over(); T.img = new Image(); T.img.src = A + "nuclei.png";
  T.q1 = lbl("call", "Where does the tumor end?"); T.q2 = lbl("call", "Who's standing at the edge?");
  T.k = [key(TUMOR, "Tumor cells", "Colon cancer"), key(CD8, "CD8 T cells", "Can kill a tumor cell, if they reach it")];
  T.a = lbl("call", "Do they get in?"); T.b = lbl("call", "Or stop at the border?");
  T.n1 = lbl("call", "One tumor cell"); T.n2 = lbl("name", `${F.near.length} neighbors`); T.n3 = lbl("name", `<span style="color:${OUTER}">${F.far} of them outside the tumor</span>`);
  T.n4 = lbl("num", `${Math.round(100 * F.far / F.near.length)}%`); T.n5 = lbl("name", "At least 25%, so it's on the inner edge");
  T.z = ZNAME.map((n, i) => lbl("call", swatch(ZCOL[i]) + n));
  T.r = ["Outside", "Expected at the edge", "Fewer: keeping away", "More: gathering"].map((x, i) => lbl("call", x)); T.r.forEach((e) => { e.style.fontSize = "44px"; });
  T.rs = lbl("name", "1 in 10 is a T cell");
  T.c = [["Spatial distance", "How far apart are two cell types?"], ["Cell–cell interaction", "Who sits next to whom?"], ["Distance gradients", "How does a marker change as you walk away?"], ["Boundaries", "Who stands at the edge of a region?"]]
    .map(([a, b]) => ({ a: lbl("call", a), b: lbl("name", b) }));
  return T.img.decode();
}
// `total` dots, twenty a row, `n` of them T cells, scattered the same way every time (`seed`)
const scatter = (total, n, seed) => { const r = (i) => { const v = Math.sin((i + 1) * 127.1 + seed * 311.7) * 43758.5453; return v - Math.floor(v); }; return new Set([...Array(total).keys()].sort((a, b) => r(a) - r(b)).slice(0, n)); };
const dots = (g, x, y, total, n, a, grow, { hollow = false, seed = 3 } = {}) => {
  if (a <= 0) return; const who = scatter(total, n, seed);
  for (let i = 0; i < total; i++) {
    const on = who.has(i), px = x + (i % 20) * 34, py = y + Math.floor(i / 20) * 34, e = cl(grow * 1.6 - i / total * 0.6);
    circle(g, px, py, 11 * e, on ? (hollow ? { stroke: CD8, w: 3, a } : { fill: CD8, a }) : { fill: "#59626d", a: a * 0.75 });
  }
};
function intro(t) {
  const g = T.g, out = 1 - acc(t, END, 0.5), go = acc(t, 2.6, 0.5); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.5); put(T.ttl, 960, 510);
  const show = (a, b, d = 0.5) => dec(t, a, d) * (1 - acc(t, b, 0.35)) * out;
  // the tissue: nuclei, then the tumor, then the CD8 T cells; closing in on one cell, and back out to the whole edge
  const seen = dec(t, 2.9, 1.2) * (1 - mov(t, V[5] - 0.5, 0.6)) * out;
  if (seen > 0) {
    const zin = mov(t, V[3] + 1.4, 1.6) * (1 - mov(t, V[4] - 0.6, 1.5)), z = L(1 + 0.05 * cl(t / 30), 6.4, zin), fx = L(D.side / 2, F.x, zin), fy = L(D.side / 2, F.y, zin);
    const s = Z0 * z, X = (x) => BOX.x + BOX.s / 2 + (x - fx) * s, Y = (y) => BOX.y + BOX.s / 2 + (y - fy) * s;
    const tum = mov(t, V[1] + 2.9, 0.9), cd = mov(t, V[1] + 5.0, 0.9), sel = zin, one = mov(t, V[3] + 3.0, 0.6) * zin, near = mov(t, V[3] + 5.0, 0.8) * zin, foreign = mov(t, V[3] + 7.2, 0.6) * zin;
    const inner = mov(t, V[3] + 10.2, 0.5), io = mov(t, V[4] - 0.2, 0.9), oo = mov(t, V[4] + 2.2, 0.9), pale = mov(t, V[4] + 4.6, 0.9);
    const isNear = T.near || (T.near = new Map(F.near));
    g.save(); g.beginPath(); g.roundRect(BOX.x, BOX.y, BOX.s, BOX.s, 14); g.clip(); g.fillStyle = "#000"; g.globalAlpha = seen; g.fillRect(BOX.x, BOX.y, BOX.s, BOX.s);
    g.globalAlpha = seen * L(0.95, 0.5, tum); g.drawImage(T.img, X(0), Y(0), D.side * s, D.side * s);
    D.cells.forEach((c, i) => {
      const r = c[0], px = X(r[0]), py = Y(r[1]); if (px < BOX.x - 160 || px > BOX.x + BOX.s + 160 || py < BOX.y - 160 || py > BOX.y + BOX.s + 160) return;
      let col = null, a = 0;
      if (c[1] === 1) { col = TUMOR; a = 0.62 * tum; } else if (c[1] === 2) { col = CD8; a = 0.95 * cd; } else { col = "#8a939d"; a = 0.16 * tum; }
      a *= L(1, 0.34, sel);
      if (near > 0 && isNear.has(i)) { const f = isNear.get(i); col = f ? mix(TUMOR, OUTER, foreign) : mix(TUMOR, PALE_IN, foreign); a = L(a, 0.85, near); }
      if (i === F.i && one > 0) { col = mix(TUMOR, inner > 0 ? ORANGE : "#ffffff", Math.max(inner, 0.35)); a = L(a, 0.95, one); }
      if (io > 0) {
        const k = [pale, io, oo, pale][c[2]], q = [0.5, 0.95, 0.95, 0.32][c[2]];
        a = L(a * L(1, 0.35, io), q, k); col = k > 0.02 ? mix(col, ZCOL[c[2]], k) : col;
      }
      if (a <= 0.005) return;
      g.beginPath(); for (let k = 0; k < r.length; k += 2) (k ? g.lineTo(X(r[k]), Y(r[k + 1])) : g.moveTo(px, py)); g.closePath();
      g.globalAlpha = seen * a; g.fillStyle = col; g.fill();
      if (i === F.i && one > 0) { g.globalAlpha = seen * one; g.strokeStyle = "#ffffff"; g.lineWidth = 4; g.stroke(); } else if (z > 2) { g.globalAlpha = seen * sel * 0.5; g.strokeStyle = "#0b0d10"; g.lineWidth = 2; g.stroke(); }
    });
    if (near > 0) { g.setLineDash([12, 12]); circle(g, X(F.x), Y(F.y), D.radius * s * L(0.2, 1, near), { stroke: "#ffffff", w: 3, a: seen * near * 0.85 }); g.setLineDash([]); }
    g.restore();
  }
  put(T.q1, RX, 470, { ax: 0, o: show(3.3, V[1] - 0.4) }); put(T.q2, RX, 570, { ax: 0, o: show(5.2, V[1] - 0.4) });
  T.k.forEach((q, i) => { const a = V[1] + [2.9, 5.0][i], y = 380 + i * 200; put(q.a, RX, y, { ax: 0, o: show(a, V[2] - 0.3) }); put(q.b, RX + 42, y + 66, { ax: 0, o: show(a + (i ? 2.0 : 0), V[2] - 0.3) }); });
  put(T.a, RX, 470, { ax: 0, o: show(V[2] + 1.5, V[3] - 0.2) }); put(T.b, RX, 570, { ax: 0, o: show(V[2] + 2.7, V[3] - 0.2) });
  const e3 = V[4] - 0.5;
  put(T.n1, RX, 330, { ax: 0, o: show(V[3] + 3.0, e3) }); put(T.n2, RX, 410, { ax: 0, o: show(V[3] + 5.0, e3) }); put(T.n3, RX, 465, { ax: 0, o: show(V[3] + 7.2, e3) });
  put(T.n4, RX, 590, { ax: 0, o: show(V[3] + 8.0, e3) }); put(T.n5, RX, 690, { ax: 0, o: show(V[3] + 9.8, e3) });
  [[1, -0.1], [2, 2.3], [0, 4.7], [3, 5.3]].forEach(([i, a], k) => put(T.z[i], RX, 380 + k * 95, { ax: 0, o: show(V[4] + a, V[5] - 0.5) }));
  // the count: one in ten outside, so one in ten expected at the edge
  const o5 = V[6] - 0.5, w1 = show(V[5] + 1.0, o5), w2 = show(V[5] + 4.4, o5), w3 = show(V[5] + 7.4, o5), w4 = show(V[5] + 10.0, o5);
  put(T.r[0], 200, 190, { ax: 0, o: w1 }); put(T.rs, 200, 245, { ax: 0, o: w1 }); dots(g, 212, 310, 100, 10, w1, (t - V[5] - 1.0) / 1.4);
  put(T.r[1], 200, 620, { ax: 0, o: w2 }); dots(g, 212, 690, 60, 6, w2, (t - V[5] - 4.4) / 1.0, { hollow: true, seed: 5 });
  put(T.r[2], 1080, 310, { ax: 0, o: w3 }); dots(g, 1092, 380, 60, 2, w3, (t - V[5] - 7.4) / 1.0, { seed: 8 }); put(T.r[3], 1080, 620, { ax: 0, o: w4 }); dots(g, 1092, 690, 60, 12, w4, (t - V[5] - 10.0) / 1.0, { seed: 11 });
  T.r[2].style.color = BLUE; T.r[3].style.color = RED;
  // the other tools, and this one
  T.c.forEach((q, i) => { const a = V[6] + [2.6, 5.9, 9.0, 13.2][i], y = 210 + i * 180, o = show(a, END) * (i < 3 ? L(1, 0.45, mov(t, V[6] + 13.0, 0.6)) : 1); q.a.style.color = i === 3 ? GOLD : "#eef1f4"; put(q.a, 480, y, { ax: 0, o }); put(q.b, 480, y + 66, { ax: 0, o }); });
}

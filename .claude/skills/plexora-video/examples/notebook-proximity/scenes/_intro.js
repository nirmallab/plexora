// ================================ opening ===================================
// Narration a01-a06 at V (the take's own `voice`). The tissue is on the left; what is said of it is on the right.
const V = window.VOICE_INTRO || [3.0, 14.8, 29.1, 40.3, 47.2, 61.0], END = V[5] + 21.8;
const BOX = { x: 90, y: 90, s: 900 }, RX = 1080, F = D.focal, Z0 = BOX.s / D.side;
const TUMOR = "#4a78c0", KCOL = ["#8a939d", "#ff4b4b", "#35c27e", "#ffc23c", TUMOR], ZONE = "#ffffff";
const swatch = (c) => `<span style="display:inline-block;width:22px;height:22px;border-radius:11px;background:${c};margin-right:20px;vertical-align:-2px"></span>`;
const key = (c, a, b) => ({ a: lbl("call", swatch(c) + a), b: lbl("name", b) });
const show_ = (t, out) => (a, b, d = 0.5) => dec(t, a, d) * (1 - acc(t, b, 0.35)) * out;
// the window of tissue. cam {x, y, z}; look(cell, i) -> [color, alpha]; after(X, Y, s) draws over it
function tissue(g, seen, cam, look, after, image = 0.95) {
  if (seen <= 0) return;
  const s = Z0 * cam.z, X = (x) => BOX.x + BOX.s / 2 + (x - cam.x) * s, Y = (y) => BOX.y + BOX.s / 2 + (y - cam.y) * s;
  g.save(); g.beginPath(); g.roundRect(BOX.x, BOX.y, BOX.s, BOX.s, 14); g.clip(); g.fillStyle = "#000"; g.globalAlpha = seen; g.fillRect(BOX.x, BOX.y, BOX.s, BOX.s);
  g.globalAlpha = seen * image; g.drawImage(T.img, X(0), Y(0), D.side * s, D.side * s);
  D.cells.forEach((c, i) => {
    const r = c[0], px = X(r[0]), py = Y(r[1]); if (px < BOX.x - 160 || px > BOX.x + BOX.s + 160 || py < BOX.y - 160 || py > BOX.y + BOX.s + 160) return;
    const [col, a, edge] = look(c, i); if (a <= 0.005) return;
    g.beginPath(); for (let k = 0; k < r.length; k += 2) (k ? g.lineTo(X(r[k]), Y(r[k + 1])) : g.moveTo(px, py)); g.closePath();
    g.globalAlpha = seen * a; g.fillStyle = col; g.fill();
    if (edge) { g.globalAlpha = seen * edge[1]; g.strokeStyle = edge[0]; g.lineWidth = edge[2]; g.stroke(); }
  });
  if (after) after(X, Y, s);
  g.restore();
}
const picture = async () => { T.img = new Image(); T.img.src = A + "nuclei.png"; await T.img.decode(); };
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Three cell types, one spot")}</div></div>`));
  T.g = over();
  T.q = ["CD8 T cells", "Macrophages", "Tregs"].map((n, i) => lbl("call", swatch(KCOL[i + 1]) + n)); T.q4 = lbl("call", "In the same spots?");
  T.k = [key(KCOL[1], "CD8 T cells", "Can kill a tumor cell"), key(KCOL[2], "Macrophages", "Eat dead cells, and steer the others"), key(KCOL[3], "Tregs", "Can hold a T cell back")];
  T.n = [lbl("call", "One cell"), lbl("name", "Who's within 60 pixels?")];
  T.y = ["CD8 T cell", "Macrophage", "Treg"].map((n, i) => lbl("call", swatch(KCOL[i + 1]) + n + ' <span style="color:#7fe0a6">✓</span>')); T.yes = lbl("call gold", "All three: it's in the zone");
  T.z = [lbl("num", `${Math.round(100 * D.cells.filter((c) => c[2]).length / D.cells.length)}%`), lbl("name", "of the cells here are in the zone")];
  T.c = [["Many of all three", "They meet by accident"], ["Few of all three, close together", "They meet because of where they are"]].map(([a, b]) => ({ a: lbl("call", a), b: lbl("name", b) })); T.c.forEach((q) => { q.a.style.fontSize = "44px"; });
  T.cq = lbl("call gold", "Zone found ÷ zone by chance");
  T.t = [["Spatial distance", "Two types: how far apart?"], ["Cell–cell interaction", "Two types: side by side? Every pair at once"], ["Hotspots", "Where is a type crowded?"], ["Proximity score", "Three or more: all in the same spot?"]].map(([a, b]) => ({ a: lbl("call", a), b: lbl("name", b) }));
  return picture();
}
const rnd = (i, k) => { const v = Math.sin((i + 1) * 127.1 + k * 311.7) * 43758.5453; return v - Math.floor(v); };
// a small tissue: a grid of cells, `n` of each of the three types, anywhere or close together
const patch = (n, close) => {
  const side = 22, pts = []; for (let i = 0; i < side * side; i++) pts.push([(i % side + 0.5 + (rnd(i, 1) - 0.5) * 0.5) / side, (Math.floor(i / side) + 0.5 + (rnd(i, 2) - 0.5) * 0.5) / side, 0]);
  const order = pts.map((p, i) => [close ? Math.min(Math.hypot(p[0] - 0.3, p[1] - 0.32), Math.hypot(p[0] - 0.68, p[1] - 0.7)) + rnd(i, 3) * 0.05 : rnd(i, 3), i]).sort((a, b) => a[0] - b[0]);
  order.slice(0, 3 * n).forEach(([, i], k) => { pts[i][2] = 1 + (k * 7 + Math.floor(rnd(i, 4) * 3)) % 3; });
  pts.forEach((p) => { p[3] = [1, 2, 3].every((k) => pts.some((q) => q[2] === k && Math.hypot(p[0] - q[0], p[1] - q[1]) < 0.085)); }); return pts;
};
const PA = patch(70, false), PB = patch(16, true);
const small = (g, pts, x, y, w, a, ring) => { if (a <= 0) return; pts.forEach((p) => { const X = x + p[0] * w, Y = y + p[1] * w; circle(g, X, Y, 7.2, { fill: p[2] ? KCOL[p[2]] : "#4a525c", a: a * (p[2] ? 0.95 : 0.75) }); if (p[3] && ring > 0) circle(g, X, Y, 10.4, { stroke: ZONE, w: 1.8, a: a * ring * 0.85 }); }); };
function intro(t) {
  const g = T.g, out = 1 - acc(t, END, 0.5), go = acc(t, 2.6, 0.5), show = show_(t, out); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.5); put(T.ttl, 960, 510);
  const zin = mov(t, V[2] + 1.0, 1.5) * (1 - mov(t, V[3] - 0.5, 1.5)), kd = V[1] + 0;
  const on = [0, mov(t, kd + 3.5, 0.8), mov(t, kd + 8.5, 0.8), mov(t, kd + 10.7, 0.8)], bg = mov(t, kd + 1.6, 0.9);
  const near = mov(t, V[2] + 2.4, 0.8) * zin, isNear = T.near || (T.near = new Map(F.near)), say = [0, V[2] + 4.6, V[2] + 6.4, V[2] + 7.4].map((a) => (a ? mov(t, a, 0.4) : 0));
  const zone = mov(t, V[3] + 1.2, 1.0), inz = mov(t, V[2] + 9.2, 0.5) * zin;
  tissue(g, dec(t, 2.9, 1.2) * (1 - mov(t, V[4] - 0.5, 0.6)) * out, { x: L(D.side / 2, F.x, zin), y: L(D.side / 2, F.y, zin), z: L(1 + 0.04 * cl(t / 30), 6.4, zin) }, (c, i) => {
    let col = KCOL[c[1]], a = c[1] === 4 ? 0.34 * bg : c[1] === 0 ? 0.13 * bg : 0.95 * on[c[1]], edge = null;
    if (zin > 0) {
      a *= L(1, 0.3, zin); edge = ["#0b0d10", 0.5 * zin, 2];
      if (isNear.has(i)) { const k = isNear.get(i), e = k >= 1 && k <= 3 ? say[k] : 0; a = L(a, k >= 1 && k <= 3 ? L(0.45, 1, e) : 0.3, near); if (e > 0) edge = ["#ffffff", e * zin, 4]; }
      if (i === F.i) { col = "#c9d2dc"; a = L(a, 0.95, zin); edge = [inz > 0 ? GOLD : "#ffffff", zin, L(4, 8, inz)]; }
    }
    if (zone > 0) { if (c[2]) { a = L(a, c[1] >= 1 && c[1] <= 3 ? 1 : 0.75, zone); col = c[1] >= 1 && c[1] <= 3 ? col : mix(col, "#dfe5ec", zone); } else { a = L(a, c[1] === 4 ? 0.16 : 0.08, zone); } }
    return [col, a, edge];
  }, (X, Y, s) => { if (near > 0) { g.setLineDash([12, 12]); circle(g, X(F.x), Y(F.y), D.radius * s * L(0.2, 1, near), { stroke: "#ffffff", w: 3, a: near * 0.85 }); g.setLineDash([]); } }, L(0.95, 0.55, bg));
  const e0 = V[1] - 0.4; [4.8, 6.0, 7.0].forEach((d, i) => put(T.q[i], RX, 350 + i * 95, { ax: 0, o: show(V[0] + d, e0) })); put(T.q4, RX, 670, { ax: 0, o: show(V[0] + 8.0, e0) });
  T.k.forEach((q, i) => { const a = kd + [3.5, 8.5, 10.7][i], y = 300 + i * 185; put(q.a, RX, y, { ax: 0, o: show(a, V[2] - 0.3) }); put(q.b, RX + 42, y + 64, { ax: 0, o: show(a + [2.8, 0.8, 1.7][i], V[2] - 0.3) }); });
  const e2 = V[3] - 0.3; put(T.n[0], RX, 270, { ax: 0, o: show(V[2] + 1.2, e2) }); put(T.n[1], RX, 336, { ax: 0, o: show(V[2] + 2.6, e2) });
  T.y.forEach((q, i) => put(q, RX, 450 + i * 90, { ax: 0, o: show(V[2] + [4.6, 6.4, 7.4][i], e2) })); put(T.yes, RX, 760, { ax: 0, o: show(V[2] + 9.2, e2) });
  put(T.z[0], RX, 490, { ax: 0, o: show(V[3] + 3.4, V[4] - 0.5) }); put(T.z[1], RX, 590, { ax: 0, o: show(V[3] + 3.7, V[4] - 0.5) });
  // chance: many cells meet by accident; a few meet where they stand
  const e4 = V[5] - 0.5, w1 = show(V[4] + 0.9, e4), w2 = show(V[4] + 8.2, e4);
  small(g, PA, 330, 170, 540, w1, mov(t, V[4] + 5.6, 0.8)); small(g, PB, 1050, 170, 540, w2, mov(t, V[4] + 9.4, 0.8));
  T.c.forEach((q, i) => { const x = [330, 1050][i], o = [w1, w2][i]; put(q.a, x, 770, { ax: 0, o }); put(q.b, x, 828, { ax: 0, o }); }); put(T.cq, 960, 930, { o: show(V[4] + 11.6, e4) });
  // the other tools, and this one
  const at = [3.8, 6.9, 12.1, 14.7]; T.t.forEach((q, i) => { const y = 210 + i * 180, o = show(V[5] + at[i], END) * (i < 3 ? L(1, 0.45, mov(t, V[5] + at[3], 0.6)) : 1); q.a.style.color = i === 3 ? GOLD : "#eef1f4"; put(q.a, 480, y, { ax: 0, o }); put(q.b, 480, y + 66, { ax: 0, o }); });
}
// ================================ the trap ===================================
// Narration d01 at 0.5: the tumor, and the room it leaves
const NE = 14.6;
function buildNests() {
  T.g = over(); T.m = [lbl("call", swatch(TUMOR) + "Tumor"), lbl("call", "Little room left"), lbl("name", "All three have to share it"), lbl("call gold", "That alone brings them together")]; return picture();
}
function nests(t) {
  const g = T.g, out = 1 - acc(t, NE, 0.4), show = show_(t, out); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  const tum = mov(t, 5.3, 0.9), im = mov(t, 7.6, 0.9);
  tissue(g, dec(t, 0.0, 0.6) * out, { x: D.side / 2, y: D.side / 2, z: 1 + 0.04 * cl(t / 14) }, (c) => (c[1] === 4 ? [TUMOR, 0.8 * tum] : c[1] === 0 ? ["#8a939d", 0.12] : [KCOL[c[1]], L(0.35, 1, im)]), null, L(0.95, 0.5, tum));
  put(T.m[0], RX, 330, { ax: 0, o: show(5.4, NE) }); put(T.m[1], RX, 470, { ax: 0, o: show(8.0, NE) }); put(T.m[2], RX, 536, { ax: 0, o: show(10.0, NE) }); put(T.m[3], RX, 690, { ax: 0, o: show(12.3, NE) });
}

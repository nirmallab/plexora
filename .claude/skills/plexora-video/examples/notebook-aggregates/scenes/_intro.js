// ================================ opening ===================================
// Narration a01-a05 at V (the take's own `voice`). The tissue is on the left; what is said of it is on the right.
const V = [3.0, 18.9, 30.9, 43.5, 60.6], END = V[4] + 20.6;
const BOX = { x: 90, y: 90, s: 900 }, RX = 1080, F = D.focal, Z0 = BOX.s / D.side;
const TUMOR = "#5b8fd6", LYM = "#ff6fc4", REST = "#8a939d", PALE = "#ffc7e8";
const swatch = (c) => `<span style="display:inline-block;width:22px;height:22px;border-radius:11px;background:${c};margin-right:20px;vertical-align:-2px"></span>`;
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
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Where cells gather")}</div></div>`));
  T.g = over();
  T.q = [lbl("call", swatch(LYM) + "Lymphocytes"), lbl("name", "T cells and B cells"), lbl("call", "Do they gather in patches?"), lbl("call", "More in some patients?")];
  T.k = [lbl("call", swatch(TUMOR) + "Tumor"), lbl("call", swatch(LYM) + "Lymphocytes"), lbl("call", "Where does it start?"), lbl("call", "Where does it end?")];
  T.n = [lbl("call", "One cell"), lbl("name", "Who's within 60 pixels?"), lbl("num", `${F.of} of ${F.near.length}`), lbl("name", "neighbors are lymphocytes"), lbl("call gold", "At least half: it's in the crowd"), lbl("call", "Every cell, then join them up"), lbl("call gold", "A patch")];
  T.c = [lbl("call", "Same cells, types at random"), lbl("name", "The tumor stays where it is"), lbl("name", "50 times over"),
    lbl("num", `${D.chance}%`), lbl("name", "of the lymphocytes in a patch by chance"), lbl("num", `${D.share}%`), lbl("name", "in the real tissue"), lbl("call gold", "What's above chance is gathering")];
  T.t = [["Cell aggregates", "How many patches, and who's in them?"], ["Hotspots", "Where is a type crowded, for its image?"], ["Neighborhood detection", "What kinds of places are there?"], ["Boundaries", "What changes across one edge?"]].map(([a, b]) => ({ a: lbl("call", a), b: lbl("name", b) }));
  return picture();
}
function intro(t) {
  const g = T.g, out = 1 - acc(t, END, 0.5), go = acc(t, 2.6, 0.5), show = show_(t, out); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.5); put(T.ttl, 960, 510);
  const zin = mov(t, V[2] + 0.6, 1.4) * (1 - mov(t, V[2] + 7.2, 1.4)), tum = mov(t, V[1] + 2.2, 0.8), lym = Math.max(0.0, mov(t, V[1] + 4.0, 0.8));
  const near = mov(t, V[2] + 2.0, 0.7) * zin, isNear = T.near || (T.near = new Map(F.near.map((i, k) => [i, k]))), yes = mov(t, V[2] + 5.4, 0.5) * zin;
  // the real types and patches, then one shuffle of them, then the real ones again
  const pat = mov(t, V[2] + 8.2, 1.4), mixd = mov(t, V[3] + 7.0, 1.2) * (1 - mov(t, V[3] + 13.4, 0.9)), hide = mov(t, V[3] + 1.0, 0.8) * (1 - mov(t, V[3] + 11.4, 0.9));
  const one = (kind, inn, p) => { const l = kind === 1, a = kind === 4 ? 0.42 * tum : l ? 0.95 * lym : 0.13 * tum, b = inn ? (l ? 1 : 0.62) : kind === 4 ? 0.2 : l ? 0.42 : 0.08; return [l ? LYM : inn && p > 0.5 ? PALE : kind === 4 ? TUMOR : REST, L(a, b, p)]; };
  tissue(g, dec(t, 3.15, 1.2) * (1 - mov(t, V[4] - 0.4, 0.6)) * out, { x: L(D.side / 2, F.x, zin), y: L(D.side / 2, F.y, zin), z: L(1 + 0.03 * cl(t / 30), 6.6, zin) }, (c, i) => {
    const p = pat * (1 - hide), r = one(c[1], c[2], p), q = one(c[3], c[4], p); let col = mixd > 0 ? mix(r[0], q[0], mixd) : r[0], a = L(r[1], q[1], mixd), edge = null;
    if (zin > 0) {
      a *= L(1, 0.35, zin); edge = ["#0b0d10", 0.5 * zin, 2];
      if (isNear.has(i)) { const e = c[1] === 1 ? mov(t, V[2] + 3.3 + 0.09 * isNear.get(i), 0.35) : 0; a = L(a, c[1] === 1 ? L(0.6, 1, e) : 0.55, near); if (e > 0) edge = ["#ffffff", e * zin, 4]; }
      if (i === F.i) { a = L(a, 1, zin); edge = [yes > 0 ? GOLD : "#ffffff", zin, L(5, 9, yes)]; }
    }
    return [col, a, edge];
  }, (X, Y, s) => { if (near > 0) { g.setLineDash([12, 12]); circle(g, X(F.x), Y(F.y), D.radius * s * L(0.2, 1, near), { stroke: "#ffffff", w: 3, a: near * 0.85 }); g.setLineDash([]); } }, L(0.95, 0.5, tum));
  const e0 = V[1] - 0.4, e1 = V[2] - 0.3, e2 = V[2] + 7.4, e3 = V[3] + 1.0, e4 = V[4] - 0.5, at = (el, y, a, b, ax = RX) => put(el, ax, y, { ax: 0, o: show(a, b) });
  at(T.q[0], 330, V[0] + 7.1, e0); at(T.q[1], 394, V[0] + 8.7, e0, RX + 42); at(T.q[2], 540, V[0] + 11.4, e0); at(T.q[3], 650, V[0] + 13.0, e0);
  at(T.k[0], 330, V[1] + 2.4, e1); at(T.k[1], 425, V[1] + 4.1, e1); at(T.k[2], 600, V[1] + 7.8, e1); at(T.k[3], 695, V[1] + 9.2, e1);
  at(T.n[0], 300, V[2] + 0.8, e2); at(T.n[1], 366, V[2] + 2.0, e2); at(T.n[2], 510, V[2] + 3.6, e2); at(T.n[3], 592, V[2] + 3.9, e2); at(T.n[4], 730, V[2] + 5.4, e2);
  at(T.n[5], 480, V[2] + 7.8, e3); at(T.n[6], 590, V[2] + 11.0, e3);
  at(T.c[0], 250, V[3] + 7.0, e4); at(T.c[1], 316, V[3] + 8.4, e4); at(T.c[2], 366, V[3] + 10.3, e4);
  at(T.c[3], 510, V[3] + 11.6, e4); at(T.c[4], 592, V[3] + 11.9, e4); at(T.c[5], 710, V[3] + 13.9, e4); at(T.c[6], 792, V[3] + 14.0, e4); at(T.c[7], 920, V[3] + 14.8, e4);
  const say = [1.6, 6.8, 11.5, 16.8]; T.t.forEach((q, i) => { const y = 210 + i * 180, o = show(V[4] + say[i], END); q.a.style.color = i === 0 ? GOLD : "#eef1f4"; put(q.a, 480, y, { ax: 0, o }); put(q.b, 480, y + 66, { ax: 0, o }); });
}

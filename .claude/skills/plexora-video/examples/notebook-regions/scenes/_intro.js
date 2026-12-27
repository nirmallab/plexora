// ================================ opening ===================================
// Narration a01-a03 at V (the take's own `voice`). The tissue is on the left; what is said of it is on the right.
const V = [3.0, 11.9, 22.8], END = 30.4;
const BOX = { x: 90, y: 90, s: 900 }, RX = 1090;
const INK = { nuclei: "#6f93ff", panck: "#ff8f29", sma: "#40d973", cd8: "#ff4b52", Tumor: "#ffd92f", Stroma: "#22d3ee" };
const swatch = (c) => `<span style="display:inline-block;width:22px;height:22px;border-radius:11px;background:${c};margin-right:20px;vertical-align:-2px"></span>`;
const key = (c, a, b) => ({ a: lbl("call", swatch(c) + a), b: lbl("name", b) });
const show_ = (t, out) => (a, b, d = 0.5) => dec(t, a, d) * (1 - acc(t, b, 0.35)) * out;
const pictures = async (names) => { T.im = {}; for (const n of names) { T.im[n] = new Image(); T.im[n].src = `${A}${n}.png`; await T.im[n].decode(); } };
const say = (q, y, o, o2 = o) => { put(q.a, RX, y, { ax: 0, o }); put(q.b, RX + 42, y + 64, { ax: 0, o: o2 }); };
// the tissue: each stain's own picture, added as light. ink {name: alpha}; after(P, scale) draws over it, P a point of the image on the page
function tissue(g, seen, ink, side, cam, after) {
  if (seen <= 0) return;
  const s = BOX.s / side * cam.z, P = (x, y) => [BOX.x + BOX.s / 2 + (x - cam.x) * s, BOX.y + BOX.s / 2 + (y - cam.y) * s];
  g.save(); g.beginPath(); g.roundRect(BOX.x, BOX.y, BOX.s, BOX.s, 14); g.clip(); g.globalAlpha = seen; g.fillStyle = "#000"; g.fillRect(BOX.x, BOX.y, BOX.s, BOX.s);
  g.globalCompositeOperation = "lighter"; const [x0, y0] = P(0, 0);
  for (const n in ink) if (ink[n] > 0) { g.globalAlpha = seen * ink[n]; g.drawImage(T.im[n], x0, y0, side * s, side * s); }
  g.globalCompositeOperation = "source-over"; if (after) after(P, s); g.restore();
}
// a ring, drawn round to `e` of its length, then filled a little
function ring(g, P, r, col, { e = 1, w = 5, fill = 0, a = 1 } = {}) {
  if (e <= 0 || a <= 0) return; const pts = []; for (let k = 0; k < r.length; k += 2) pts.push(P(r[k], r[k + 1])); pts.push(pts[0]);
  let len = 0; for (let k = 1; k < pts.length; k++) len += Math.hypot(pts[k][0] - pts[k - 1][0], pts[k][1] - pts[k - 1][1]);
  g.beginPath(); pts.forEach((p, k) => (k ? g.lineTo(...p) : g.moveTo(...p)));
  if (fill > 0) { g.globalAlpha = a * fill; g.fillStyle = col; g.fill(); }
  g.globalAlpha = a; g.strokeStyle = col; g.lineWidth = w; g.lineJoin = "round"; g.lineCap = "butt"; g.setLineDash(e < 1 ? [len * e, len] : []); g.stroke(); g.setLineDash([]);
}
const outlines = (g, kind, e, fill, a = 1) => (P) => D.rois.filter((r) => r[0] === kind).forEach((r) => ring(g, P, r[1], INK[kind], { e, fill, a }));
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Compare two regions")}</div></div>`));
  T.g = over();
  T.q = [lbl("call", "Who gets into the tumor?"), lbl("call", "Who stays around it?")];
  T.k = [key(INK.panck, "Pan-CK", "Marks the tumor cells"), key(INK.sma, "SMA", "Marks the stroma, the tissue in between")];
  T.r = [key(INK.Tumor, "Tumor", "Outlined by eye"), key(INK.Stroma, "Stroma", "Outlined by eye")]; T.c = lbl("call gold", "Who's inside each one?");
  return pictures(["nuclei", "panck", "sma"]);
}
function intro(t) {
  const g = T.g, out = 1 - acc(t, END, 0.5), go = acc(t, 2.6, 0.5), show = show_(t, out); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.5); put(T.ttl, 960, 510);
  const ck = mov(t, V[1] + IT.ck, 1.0), sm = mov(t, V[1] + IT.sm, 1.0), e1 = mov(t, V[2] + IT.t, 1.6), e2 = mov(t, V[2] + IT.s, 1.6), dim = 1 - 0.35 * mov(t, V[2] + IT.t, 1.0);
  tissue(g, dec(t, 2.9, 1.2) * out, { nuclei: L(0.9, 0.7, ck) * dim, panck: 0.95 * ck * dim, sma: 0.95 * sm * dim }, D.side, { x: D.side / 2, y: D.side / 2, z: 1 + 0.03 * cl(t / 36) }, (P) => {
    outlines(g, "Tumor", e1, 0.16 * mov(t, V[2] + IT.t + 1.0, 0.8))(P); outlines(g, "Stroma", e2, 0.16 * mov(t, V[2] + IT.s + 1.0, 0.8))(P); });
  T.q.forEach((q, i) => put(q, RX, 480 + i * 100, { ax: 0, o: show(V[0] + IT.q[i], V[1] - 0.3) }));
  T.k.forEach((q, i) => { const a = V[1] + [IT.ck, IT.sm][i]; say(q, 420 + i * 190, show(a, V[2] - 0.3), show(a + 1.2, V[2] - 0.3)); });
  T.r.forEach((q, i) => say(q, 330 + i * 190, show(V[2] + [IT.t, IT.s][i], END))); put(T.c, RX, 740, { ax: 0, o: show(V[2] + IT.c, END) });
}
// when each thing is said, in seconds after its line starts
const IT = { q: [6.2, 7.4], ck: 1.9, sm: 5.4, t: 1.7, s: 3.0, c: 4.4 };
// ================================ the trap ===================================
// Narration d01 at 0.5
const TT = { full: 5.4, not: 7.5, put: 9.0, bars: 13.0, ck: 16.2, rest: 19.6, low: 21.5 }, TE = 23.4;
function buildTrap() {
  T.g = over(); T.m = [lbl("call", swatch(INK.Tumor) + "Drawn around tumor cells"), lbl("call", swatch(INK.panck) + "Full of tumor cells"), lbl("call gold", "Not a result"), lbl("name", "Whatever you draw a region by, you'll find in it")];
  T.b = [["Tumor", 91.5], ["Stroma", 1.5]].map(([n, v]) => ({ n: lbl("call", n), v, c: lbl("call", `${Math.round(v)}%`) }));
  T.h = lbl("head", "What each region holds"); T.l = [lbl("name", swatch("#5B8FD6") + "Tumor cells"), lbl("name", swatch("#d9b45a") + "Everyone else")]; T.w = lbl("call gold", "Every other type looks low");
  return pictures(["nuclei", "panck", "sma"]);
}
function trap(t) {
  const g = T.g, out = 1 - acc(t, TE, 0.4), show = show_(t, out), sw = TT.bars - 0.5; cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  tissue(g, dec(t, 0, 0.6) * (1 - acc(t, sw, 0.4)), { nuclei: 0.5, panck: L(0.6, 1, mov(t, TT.full - 0.5, 0.8)), sma: 0.35 }, D.side, { x: 1180, y: 760, z: L(1.35, 1.5, mov(t, 0, 14)) }, (P) => outlines(g, "Tumor", mov(t, 1.0, 1.8), 0.08)(P));
  put(T.m[0], RX, 380, { ax: 0, o: show(2.6, sw) }); put(T.m[1], RX, 490, { ax: 0, o: show(TT.full, sw) }); put(T.m[2], RX, 660, { ax: 0, o: show(TT.not, sw) }); put(T.m[3], RX, 730, { ax: 0, o: show(TT.put, sw) });
  const o = show(TT.bars, TE), X0 = 460, W = 1160; put(T.h, X0, 250, { ax: 0, o });
  T.b.forEach((b, i) => {
    const y = 390 + i * 230, k = mov(t, TT.bars + 0.3 + i * 0.3, 1.0), w = W * k * b.v / 100; put(b.n, X0 - 40, y + 55, { ax: 1, o });
    g.globalAlpha = o; g.fillStyle = "#5B8FD6"; g.fillRect(X0, y, w, 110); g.fillStyle = "#d9b45a"; g.fillRect(X0 + w, y, (W * k - w), 110); g.globalAlpha = 1;
    if (i) put(b.c, X0, y, { o: 0 }); else { put(b.c, X0 + w / 2, y + 55, { o: show(TT.ck, TE) }); const r = show(TT.rest, TE); line(g, X0 + w, y + 126, X0 + W, y + 126, "#d9b45a", 5, r); }
  });
  T.l.forEach((q, i) => put(q, X0 + i * 330, 860, { ax: 0, o: show(TT.bars + 0.6, TE) })); put(T.w, X0 + W, 860, { ax: 1, o: show(TT.low, TE) }); T.w.style.fontSize = "46px";
}
// ================================ whose light is it ===================================
// Narration f03 at 0.5
const LT = { ck: 2.9, pack: 4.8, light: 7.9, not: 10.5 }, LE = 13.9;
function buildLight() {
  T.g = over(); T.k = [key(INK.cd8, "A CD8 T cell", "Inside the tumor"), key(INK.panck, "Pan-CK", "Made by the tumor cells around it")]; T.w = [lbl("call gold", "Their light lands in its outline"), lbl("name", "The T cell didn't change")];
  return pictures(["c_nuclei", "c_panck", "c_cd8"]);
}
function light(t) {
  const g = T.g, out = 1 - acc(t, LE, 0.4), show = show_(t, out), C = D.cell, ck = mov(t, LT.ck, 1.0), pk = mov(t, LT.pack, 0.8), lt = mov(t, LT.light, 0.8); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  tissue(g, dec(t, 0, 0.6) * out, { c_nuclei: 0.75, c_cd8: L(1, 0.75, lt), c_panck: ck }, C.side, { x: C.side / 2, y: C.side / 2, z: L(1.05, 1.7, mov(t, LT.pack - 0.6, 2.6)) }, (P, s) => {
    C.rings.forEach((r, i) => { if (i !== C.i && r[1] === "Epithelial") ring(g, P, r[0], "#ffc48a", { w: 2.5, a: 0.75 * pk }); }); ring(g, P, C.rings[C.i][0], "#ffffff", { e: mov(t, 1.0, 1.0), w: L(5, 8, lt) }); });
  say(T.k[0], 330, show(1.0, LE)); say(T.k[1], 520, show(LT.ck, LE), show(LT.pack, LE)); T.w.forEach((q, i) => put(q, RX, 730 + i * 74, { ax: 0, o: show([LT.light, LT.not][i], LE) }));
}

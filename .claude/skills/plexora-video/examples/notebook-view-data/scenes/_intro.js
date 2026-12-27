// ================================ opening ===================================
// Narration a01-a03 at V (the take's own `voice`). Every square is one image of the data, every dot one of its cells.
const V = window.VOICE_INTRO || [2.6, 16.9, 23.4], END = V[2] + 12.6, ODD = "CRC_29";
const TILE = 182, GAP = 12, COLS = 9, X0 = (1920 - COLS * TILE - (COLS - 1) * GAP) / 2, Y0 = (1080 - 5 * TILE - 4 * GAP) / 2;
const at = (i) => { const r = Math.floor(i / COLS), n = Math.min(COLS, D.images.length - r * COLS), x0 = (1920 - n * TILE - (n - 1) * GAP) / 2; return [x0 + (i % COLS) * (TILE + GAP), Y0 + r * (TILE + GAP)]; };
const VIR = ["#440154", "#472d7b", "#3b528b", "#2c728e", "#21918c", "#28ae80", "#5ec962", "#addc30", "#fde725"].map((h) => h);
const ramp = (v) => { const p = (v / 99) * (VIR.length - 1), i = Math.min(VIR.length - 2, Math.floor(p)); return mix(VIR[i], VIR[i + 1], p - i); };
// one image's cells on a canvas of its own, `px` wide (twice the page's scale kept, so it stays sharp)
function tile(im, px, by, r) {
  const c = document.createElement("canvas"), k = px * DPR; c.width = c.height = k; const g = c.getContext("2d"); g.scale(k / 1000, k / 1000);
  for (let i = 0; i < im.x.length; i++) { g.fillStyle = by === "k" ? T.ramp[im.k[i]] : D.types[im.t[i]]; g.beginPath(); g.arc(im.x[i], im.y[i], r, 0, 7); g.fill(); }
  return c;
}
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("What is in your data?")}</div></div>`));
  T.ramp = Array.from({ length: 100 }, (_, v) => ramp(v));
  T.tiles = D.images.map((im) => ({ name: im.name, t: tile(im, TILE, "t", 6.2), k: tile(im, TILE, "k", 6.2) }));
  T.big = tile(D.images.find((im) => im.name === ODD), 820, "k", 5.2);
  T.g = over(); T.n = [[D.cells.toLocaleString("en-US"), "cells"], [D.images.length, "images"], [D.patients, "patients"], [D.markers, "markers"]].map(([a, b]) => ({ a: lbl("num", String(a)), b: lbl("name", b) }));
  T.q = [lbl("call gold", "What is in there?"), lbl("call gold", "Does it look right?")];
  T.w = [lbl("num", ODD), lbl("name", "Ki67, a marker of dividing cells"), lbl("call", "A bad stain?"), lbl("call", "Or is it real?")];
}
function intro(t) {
  const g = T.g, out = 1 - acc(t, END, 0.5), go = acc(t, V[0] - 0.4, 0.5); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  const show = (a, b, d = 0.5) => dec(t, a, d) * (1 - acc(t, b, 0.35)) * out;
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, V[0] - 0.5); put(T.ttl, 960, 510);
  // the numbers, as they are said; then the two questions
  const N = V.n || [2.6, 4.7, 5.7, 6.1], e1 = V[1] - 0.6;
  T.n.forEach((q, i) => { const x = 330 + i * 420, o = show(V[0] + N[i], e1); put(q.a, x, 400, { o }); put(q.b, x, 480, { o }); });
  (V.q || [11.1, 12.2]).forEach((d, i) => put(T.q[i], 960, 660 + i * 100, { o: show(V[0] + d, e1) }));
  // every image, one after the other; then the same cells by Ki67
  const gone = acc(t, V[2] + (V.odd || 6.6) + 0.2, 0.7), by = mov(t, V[2] + 0.5, 1.4);
  T.tiles.forEach((q, i) => {
    const [x, y] = at(i), a = dec(t, V[1] - 0.2 + i * 0.045, 0.6) * out; if (a <= 0) return;
    const odd = q.name === ODD, dim = odd ? 1 : 1 - 0.88 * gone, s = L(0.9, 1, a);
    g.save(); g.translate(x + TILE / 2, y + TILE / 2); g.scale(s, s);
    g.globalAlpha = a * dim * (odd ? 1 - mov(t, V[2] + (V.odd || 6.6) + 0.5, 0.5) : 1); g.fillStyle = "#0d1014"; g.beginPath(); g.roundRect(-TILE / 2, -TILE / 2, TILE, TILE, 8); g.fill();
    const A0 = g.globalAlpha; g.globalAlpha = A0 * (1 - by); if (by < 1) g.drawImage(q.t, -TILE / 2, -TILE / 2, TILE, TILE); g.globalAlpha = A0 * by; if (by > 0) g.drawImage(q.k, -TILE / 2, -TILE / 2, TILE, TILE);
    g.restore();
  });
  // the odd one: ringed where it stands, then close
  const i = D.images.findIndex((im) => im.name === ODD), [ox, oy] = at(i), ring = show(V[2] + (V.odd || 6.6) - 1.6, V[2] + (V.odd || 6.6) + 0.5, 0.4);
  if (ring > 0) { g.globalAlpha = ring; g.strokeStyle = GOLD; g.lineWidth = 4; g.beginPath(); g.roundRect(ox - 6, oy - 6, TILE + 12, TILE + 12, 12); g.stroke(); g.globalAlpha = 1; }
  const z = mov(t, V[2] + (V.odd || 6.6) + 0.4, 1.3);
  if (z > 0) { const w = L(TILE, 820, z), x = L(ox, 130, z), y = L(oy, 130, z); g.globalAlpha = Math.min(1, z * 6) * out; g.fillStyle = "#0d1014"; g.beginPath(); g.roundRect(x, y, w, w, 12); g.fill(); g.drawImage(T.big, x, y, w, w); g.globalAlpha = 1; }
  const f = V.w || [7.8, 8.1, 8.8, 10.1]; [360, 440, 600, 690].forEach((y, k) => put(T.w[k], 1060, y, { ax: 0, o: show(V[2] + f[k], END) }));
}

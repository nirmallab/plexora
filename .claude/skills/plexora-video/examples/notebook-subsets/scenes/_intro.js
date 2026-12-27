// ================================ opening ===================================
// Narration a01-a03 at V (the take's own `voice`). One image of the data: every dot is one of its cells, at its place.
// The groups are the ones the video makes; a copy of the file holds only its own cells, the tree shows the rest in gray.
const V = window.VOICE_INTRO || [2.6, 18.0, 28.0], END = V[2] + (V.end || 8.6);
const C = { n: 6 };                                                    // a card: its picture, its file name, its name in the tree
const W0 = 372, GX = 60, X1 = (i) => (1920 - 4 * W0 - 3 * GX) / 2 + i * (W0 + GX) + W0 / 2;
// cells on a canvas of their own: `keep` in color, the rest left out or gray
function tile(px, keep, r, rest) {
  const c = document.createElement("canvas"), k = px * DPR; c.width = c.height = k; const g = c.getContext("2d"); g.scale(k / 1000, k / 1000);
  for (const on of rest ? [false, true] : [true]) for (let i = 0; i < D.x.length; i++) {
    if (keep(i) !== on) continue; g.fillStyle = on ? D.types[D.t[i]] : "#2a3038"; g.beginPath(); g.arc(D.x[i], D.y[i], on ? r : 5, 0, 7); g.fill();
  }
  return c;
}
const IS = { all: () => true, T: (i) => D.g[i] > 0, P: (i) => D.g[i] > 1, U: (i) => D.g[i] > 2, E: (i) => D.e[i] === 1, K: (i) => D.k[i] === 1 };
const CARDS = [["all", "CRC.h5ad", "All cells", 5.4], ["T", "CRC_Tcells.h5ad", "T cells", 6.6], ["P", "CRC_Tcells_PD1.h5ad", "PD-1 positive", 7.6], ["U", "CRC_Tcells_PD1_tumor.h5ad", "In the tumor", 9]];
const MORE = [["T", "CRC_Tcells_v2.h5ad", 6.6], ["P", "CRC_PD1_new.h5ad", 7.6], ["U", "CRC_tumor_final.h5ad", 9], ["P", "CRC_PD1_final2.h5ad", 7.6]];
const SIDE = [["E", "Tumor cells", 1, 5.4], ["K", "Dividing", 2, 8]];   // the tree's other branches
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Just the T cells")}</div></div>`));
  T.g = over();
  T.c = CARDS.map(([k, f, n, r]) => ({ only: tile(W0, IS[k], r, false), rest: tile(W0, IS[k], r, true), f: lbl("mk", f), n: lbl("name", n) }));
  T.m = MORE.map(([k, f, r]) => ({ only: tile(W0, IS[k], r, false), f: lbl("mk", f) }));
  T.s = SIDE.map(([k, n, , r]) => ({ rest: tile(W0, IS[k], r, true), n: lbl("name", n) }));
  T.q = [lbl("call gold", "Which one came from which?"), lbl("call gold", "Which one made your plot?")];
}
function card(g, pic, x, y, w, a, { edge = "rgba(255,255,255,0.18)", pic2 = null, mix2 = 0 } = {}) {
  if (a <= 0) return;
  g.save(); g.globalAlpha = a; g.translate(x - w / 2, y - w / 2); g.fillStyle = "#0d1014"; g.beginPath(); g.roundRect(0, 0, w, w, 12); g.fill(); g.strokeStyle = edge; g.lineWidth = 1.5; g.stroke();
  const m = w * 0.05, i = w - 2 * m; g.globalAlpha = a * (1 - mix2); if (mix2 < 1) g.drawImage(pic, m, m, i, i); g.globalAlpha = a * mix2; if (pic2 && mix2 > 0) g.drawImage(pic2, m, m, i, i);
  g.restore();
}
function intro(t) {
  const g = T.g, out = 1 - acc(t, END, 0.5), go = acc(t, V[0] - 0.4, 0.5); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, V[0] - 0.5); put(T.ttl, 960, 510);
  // when each copy is said; then more of them; then the tree
  const N = V.copies || [-0.1, 2.6, 7.4, 10.6], small = mov(t, V[1] - 0.2, 1.0), more = V[1] + 0.9, tree = mov(t, V[2] + (V.tree || 1.4), 1.2);
  const Y2 = 330, Y3 = 720, W2 = 268, cols = (i) => 960 + (i - 1.5) * 430, TY = 370, TB = 770, TW = 300, TX = (i) => 960 + (i - 1.5) * 440;
  const lost = acc(t, V[2] + (V.tree || 1.4) - 0.5, 0.4);
  // the tree's lines, under its cards
  const ln = (x1, y1, x2, y2, a) => { if (a > 0) line(g, x1, y1, L(x1, x2, a), L(y1, y2, a), "#5b6673", 3, out); };
  const t3 = V[2] + (V.tree || 1.4) + 1.0;
  for (let i = 0; i < 3; i++) ln(TX(i) + TW / 2, TY, TX(i + 1) - TW / 2, TY, dec(t, t3 + i * 0.35, 0.4));
  SIDE.forEach(([, , k], i) => { const a = dec(t, t3 + 1.3 + i * 0.35, 0.4), x = TX(k) - TW / 2 - 70; ln(x, TY, x, TB, a); ln(x, TB, TX(k) - TW / 2, TB, dec(t, t3 + 1.55 + i * 0.35, 0.3)); });
  T.c.forEach((q, i) => {
    const a = dec(t, V[0] + N[i], 0.6) * out, x0 = i ? L(X1(i - 1), X1(i), dec(t, V[0] + N[i], 0.7)) : X1(0);
    const x = L(L(x0, cols([2, 0, 3, 1][i]), small), TX(i), tree), y = L(L(500, [Y2, Y3, Y3, Y2][i], small), TY, tree), w = L(L(W0, W2, small), TW, tree);
    card(g, q.only, x, y, w, a, { pic2: q.rest, mix2: tree, edge: i && t < V[0] + N[i] + 1.2 && t > V[0] + N[i] ? GOLD : undefined });
    put(q.f, x, y + w / 2 + 32, { o: a * (1 - lost) }); put(q.n, x, y + w / 2 + 36, { o: dec(t, t3 - 0.3 + i * 0.2, 0.4) * out });
  });
  T.m.forEach((q, i) => {
    const a = dec(t, more + i * 0.35, 0.5) * (1 - lost) * out, x = cols([0, 2, 1, 3][i]), y = [Y2, Y3, Y3, Y2][i];
    card(g, q.only, x, y, W2 * L(0.9, 1, dec(t, more + i * 0.35, 0.5)), a); put(q.f, x, y + W2 / 2 + 32, { o: a });
  });
  T.s.forEach((q, i) => { const a = dec(t, t3 + 1.6 + i * 0.35, 0.5) * out, x = TX(SIDE[i][2]); card(g, q.rest, x, TB, TW, a); put(q.n, x, TB + TW / 2 + 36, { o: a }); });
  // the two questions stand over the files, which step back
  const f = V.q || [4.0, 6.6], dim = dec(t, V[1] + f[0] - 0.2, 0.5) * (1 - lost);
  if (dim > 0) { g.globalAlpha = 0.72 * dim; g.fillStyle = "#050607"; g.fillRect(0, 0, 1920, 1080); g.globalAlpha = 1; T.c.concat(T.m).forEach((q) => { q.f.style.opacity = String(+q.f.style.opacity * (1 - dim)); }); }
  f.forEach((d, i) => put(T.q[i], 960, 480 + i * 110, { o: dec(t, V[1] + d, 0.5) * (1 - lost) * out }));
}

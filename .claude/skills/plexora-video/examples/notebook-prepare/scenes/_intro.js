// ================================ the maps ===================================
const DARK = "#1c2330", ONE = 60000;
// one map as a picture: every dot at its place, the far island a little larger
function mapPic(name, size) {
  const c = document.createElement("canvas"); c.width = c.height = size * DPR; const g = c.getContext("2d"), m = D.maps[name], k = size * DPR / 1000;
  const r = Math.max(1, 1.5 * size / 960) * DPR; for (let i = 0; i < D.kind.length; i++) { g.fillStyle = D.colors[D.kind[i]]; g.fillRect(m[2 * i] * k - r / 2, m[2 * i + 1] * k - r / 2, r, r); }
  return c;
}
const middle = (m) => { let x = [], y = []; D.far.forEach((f, i) => { if (f) { x.push(m[2 * i]); y.push(m[2 * i + 1]); } }); x.sort((a, b) => a - b); y.sort((a, b) => a - b); return [x[x.length >> 1], y[y.length >> 1]]; };
// ================================ opening ===================================
// Narration a01-a05 at V (the take's own `voice`).
const V = [3.0, 17.25, 25.6, 36.55, 52.6], END = 62.8;
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("From counts to a map")}</div></div>`));
  T.g = over(); T.m = mapPic("s0", 960);
  T.big = lbl("num", "458,981 cells"); T.who = lbl("name", "Colon, nine people"); T.close = lbl("call", "Close: similar genes"); T.q = lbl("call", "A new kind of cell?"); T.q.style.color = GOLD;
  T.gen = D.table.genes.map((x) => lbl("mk", x)); T.cel = D.table.rows.map((_, i) => lbl("mk", `Cell ${i + 1}`)); T.num = D.table.rows.map((r) => r.map((v) => lbl("pt", String(v)))); T.more = lbl("call", "980 genes"); T.more.style.color = GOLD;
  T.h = [lbl("call", "Plasma cell 1"), lbl("call", "Plasma cell 2")]; T.tot = [lbl("num", ""), lbl("num", "")]; T.tot.forEach((e) => { e.style.fontSize = "64px"; }); T.pg = D.pair.genes.map((x) => lbl("name", x)); T.say = [lbl("call", "Scaled to the same total"), lbl("call", "After the log")]; T.say.forEach((e) => { e.style.color = GOLD; });
}
function intro(t) {
  const g = T.g, out = 1 - acc(t, END, 0.5), go = acc(t, 2.6, 0.5); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.5); put(T.ttl, 960, 510);
  const show = (a, b, d = 0.5) => dec(t, a, d) * (1 - acc(t, b, 0.35)) * out;
  // the map, drawn in from the left; its far island ringed
  const S = 960, bx = 60, by = 60, gone = V[2] - 0.5, w = show(2.9, gone, 0.6), sweep = mov(t, 3.0, 2.6);
  if (w > 0) { g.globalAlpha = w; g.drawImage(T.m, 0, 0, S * sweep * DPR, S * DPR, bx, by, S * sweep, S); g.globalAlpha = 1; }
  const [fx, fy] = middle(D.maps.s0), rx = bx + fx * S / 1000, ry = by + fy * S / 1000, ring = show(V[0] + 10.2, gone);
  circle(g, rx, ry, L(150, 46, dec(t, V[0] + 10.2, 0.9)), { stroke: GOLD, w: 4, a: ring });
  put(T.big, 1130, 330, { ax: 0, o: show(V[0] + 1.9, gone) }); put(T.who, 1134, 410, { ax: 0, o: show(V[0] + 4.8, gone) }); put(T.close, 1130, 540, { ax: 0, o: show(V[0] + 7.1, gone) });
  line(g, rx + 56, ry, L(rx + 56, 1110, mov(t, V[1] + 0.1, 0.5)), ry, GOLD, 3, show(V[1], gone)); put(T.q, 1130, ry, { ax: 0, o: show(V[1] + 0.3, gone) });
  // the table: a cell, a gene, a count; then 980 columns
  const a3 = show(V[2] + 0.2, V[3] - 0.4), X = (c) => 520 + c * 150, Y = (r) => 300 + r * 88, rowOn = show(V[2] + 1.7, V[2] + 3.2, 0.3), colOn = show(V[2] + 3.2, V[2] + 5.0, 0.3), cellOn = show(V[2] + 5.0, V[2] + 7.8, 0.3), wide = mov(t, V[2] + 7.8, 1.6);
  if (a3 > 0) {
    const box = (x, y, ww, hh, a) => { if (a <= 0) return; g.globalAlpha = a; g.fillStyle = "rgba(233,194,90,0.22)"; g.strokeStyle = GOLD; g.lineWidth = 3; g.beginPath(); g.roundRect(x, y, ww, hh, 10); g.fill(); g.stroke(); g.globalAlpha = 1; };
    box(330, Y(2) - 38, 1190, 76, rowOn * a3); box(X(2) - 66, 188, 132, 7 * 88 + 72, colOn * a3); box(X(2) - 58, Y(2) - 36, 116, 72, cellOn * a3);
    for (let r = 0; r < 8; r++) line(g, 330, Y(r) - 44, L(1520, 1920, wide), Y(r) - 44, "#2a323c", 2, a3);
    // the rest of the genes, as columns too many to read
    for (let c = 0; c < 60; c++) { const x = 1560 + c * 9, on = cl(wide * 60 - c); if (x < 1920 && on > 0) for (let r = 0; r < 7; r++) { const v = D.table.wide[r][c]; g.globalAlpha = a3 * on * 0.85; g.fillStyle = v ? mix2("#3a4350", GOLD, Math.min(1, 0.35 + v / 6)) : "#222a34"; g.fillRect(x, Y(r) - 26, 6, 52); } } g.globalAlpha = 1;
  }
  T.gen.forEach((e, c) => put(e, X(c), 218, { o: a3 })); T.cel.forEach((e, r) => put(e, 350, Y(r), { ax: 0, o: a3 })); T.num.forEach((q, r) => q.forEach((e, c) => { e.style.color = D.table.rows[r][c] ? "#eef1f4" : "#59626d"; put(e, X(c), Y(r), { o: a3 }); }));
  put(T.more, 1720, 130, { o: show(V[2] + 8.3, V[3] - 0.4) });
  // two real plasma cells, one read twice as deep; the same total; then the log
  const a4 = show(V[3] + 0.3, END), two = dec(t, V[3] + 4.0, 0.9), same = mov(t, V[3] + 11.7, 1.6), log = mov(t, V[4] + 5.1, 1.6), TO = 200, P = D.pair, ONEPX = 9.4;
  [P.a, P.b].forEach((vals, s) => {
    const tot = P.total[s], k = L(1, TO / tot, same), sgn = s ? 1 : -1, seen = s ? show(V[3] + 1.2, END) : a4;
    put(T.h[s], 960 + sgn * 480, 130, { o: seen }); T.tot[s].textContent = `${Math.round(L(tot, TO, same))} counts`; T.tot[s].style.color = same > 0.5 ? GOLD : "#eef1f4"; put(T.tot[s], 960 + sgn * 480, 208, { o: seen * (s ? dec(t, V[3] + 4.0, 0.4) : dec(t, V[3] + 3.2, 0.4)) * (1 - 0.7 * log) });
    vals.forEach((v, i) => { const y = 312 + i * 76, len = L(v * k * ONEPX, Math.log1p(v * k) * 150, log) * (s ? 0.35 + 0.65 * two : 1) * dec(t, V[3] + 0.5 + i * 0.05, 0.6); g.globalAlpha = seen; g.fillStyle = D.colors[D.types.indexOf("Plasma cell")]; g.beginPath(); g.roundRect(s ? 1060 : 860 - len, y - 22, Math.max(2, len), 44, 6); g.fill(); g.globalAlpha = 1; });
  });
  T.pg.forEach((e, i) => { const loud = i < 3 ? dec(t, V[4] + 1.6, 0.4) * (1 - log) : 0; e.style.color = mix2("#eef1f4", GOLD, loud); put(e, 960, 312 + i * 76, { o: a4 }); });
  put(T.say[0], 960, 1020, { o: show(V[3] + 11.7, V[4] + 1.2) }); put(T.say[1], 960, 1020, { o: show(V[4] + 5.1, END) });
}
const rgb = (c) => (c[0] === "#" ? hex(c) : c.match(/\d+/g).map(Number));
const mix2 = (a, b, e) => { if (e <= 0) return a; if (e >= 1) return b; const p = rgb(a), q = rgb(b); return `rgb(${p.map((v, i) => Math.round(L(v, q[i], e))).join(",")})`; };

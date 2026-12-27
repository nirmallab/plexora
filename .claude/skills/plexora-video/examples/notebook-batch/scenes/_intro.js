// ================================ opening ===================================
// Narration a01-a05 at V (the take's own `voice`).
const V = [3.0, 17.6, 34.8, 44.0, 56.0], END = 61.3;
const OKC = "#5ec962", SICK = "#e0785c", HEAL = "#5fa8e8", MON = "#e9c25a", TUE = "#8d7bf0";
const rnd = (n) => { let s = n * 7919 + 17; return () => ((s = (s * 16807) % 2147483647) - 1) / 2147483646; };
// three kinds of cells, as three groups of dots: the same draw for both days
const gauss = (r) => Math.sqrt(-2 * Math.log(r() + 1e-9)) * Math.cos(6.2832 * r());
const KINDS = [[-250, 60, 60], [40, -150, 52], [230, 110, 56]].map(([x, y, s], k) => { const r = rnd(k + 3); return [...Array(110)].map(() => [x + gauss(r) * s, y + gauss(r) * s * 0.8, gauss(r) * 9, gauss(r) * 9]); });
const SHIFT = [190, -150];
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Batch correction")}</div></div>`));
  T.g = over();
  T.nm = D.samples.map((n) => lbl("name", n.replace("_", " ").replace("Crohns", "Crohn's")));
  T.big = lbl("call", "One dot, one cell"); T.big2 = lbl("call", "One color, one person"); T.big3 = lbl("call gold", "They don't mix"); T.or1 = lbl("call gold", "People?"); T.or2 = lbl("call gold", "Or the lab?");
  T.mon = lbl("call", "Monday"); T.tue = lbl("call", "Tuesday"); T.mon.style.color = MON; T.tue.style.color = TUE;
  T.same = lbl("name", "The same tissue"); T.be = lbl("call gold", "A batch effect");
  T.why = lbl("name", "It doesn't know why they were apart");
  T.d1 = lbl("call", "Monday"); T.d2 = lbl("call", "Tuesday"); T.h = lbl("name", "All the healthy samples"); T.s = lbl("name", "All the sick samples");
  T.eq = lbl("call gold", "The day and the disease are the same thing"); T.gone = lbl("call", "Take out one, and you take out the other");
  T.q = ["Do I need this?", "Did it work?", "What did it cost me?"].map((x) => lbl("call", x)); T.q.forEach((e) => { e.style.color = GOLD; });
}
function tube(g, x, y, h, col, a) {       // one sample: a small slide with a piece of tissue on it
  if (a <= 0) return; g.save(); g.globalAlpha = a; g.beginPath(); g.roundRect(x - 34, y - h / 2, 68, h, 8); g.fillStyle = "rgba(255,255,255,0.07)"; g.fill(); g.strokeStyle = "rgba(255,255,255,0.35)"; g.lineWidth = 1.5; g.stroke();
  g.beginPath(); g.ellipse(x, y + 6, 21, 32, 0.35, 0, 7); g.fillStyle = col; g.fill(); g.restore();
}
function intro(t) {
  const g = T.g, out = 1 - acc(t, END, 0.5), go = acc(t, 2.6, 0.5); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.5); put(T.ttl, 960, 510);
  const show = (a, b, d = 0.5) => dec(t, a, d) * (1 - acc(t, b, 0.35)) * out;
  // the map of real cells: gray, then a color for each person
  const mp = dec(t, 2.9, 1.0) * (1 - mov(t, V[1] + 4.0, 0.7)), col = mov(t, V[0] + 5.6, 1.4), S = 960, mx = 90, my = 60;
  if (mp > 0) { const n = D.map.length; for (let i = 0; i < n; i++) { const c = D.map[i]; g.globalAlpha = mp * L(0.55, 0.85, col); g.fillStyle = mix("#7a838d", D.colors[c[2]], col); g.beginPath(); g.arc(mx + c[0] * S, my + c[1] * S, 1.9, 0, 7); g.fill(); } g.globalAlpha = 1; }
  put(T.big, 1230, 210, { ax: 0, o: show(V[0] + 1.7, V[1] + 4.0) }); put(T.big2, 1230, 300, { ax: 0, o: show(V[0] + 5.6, V[1] + 4.0) });
  T.nm.forEach((e, i) => { const y = 400 + i * 52, a = show(V[0] + 6.0 + i * 0.08, V[1] + 4.0); circle(g, 1246, y, 11, { fill: D.colors[i], a }); put(e, 1280, y, { ax: 0, o: a }); });
  put(T.big3, 1230, 930, { ax: 0, o: show(V[0] + 9.5, V[1] - 0.2) }); put(T.or1, 1230, 930, { ax: 0, o: show(V[1] + 0.6, V[1] + 4.0) }); put(T.or2, 1470, 930, { ax: 0, o: show(V[1] + 2.3, V[1] + 4.0) });
  // the same tissue on two days: three kinds of cells, and the same three a little further on; then slid back
  const d1 = show(V[1] + 5.4, V[3] - 0.4), d2 = show(V[1] + 7.0, V[3] - 0.4), sh = mov(t, V[1] + 9.0, 1.2) * (1 - mov(t, V[2] + 1.8, 1.8)), ox = 960, oy = 560, u = 1.35;
  KINDS.forEach((k) => k.forEach((p) => {
    circle(g, ox + p[0] * u, oy + p[1] * u, 6.5, { fill: MON, a: d1 * 0.85 });
    circle(g, ox + (p[0] + p[2] + SHIFT[0] * sh) * u, oy + (p[1] + p[3] + SHIFT[1] * sh) * u, 6.5, { fill: TUE, a: d2 * 0.85 });
  }));
  put(T.same, 960, 120, { o: show(V[1] + 4.8, V[1] + 13.4) }); put(T.mon, 300, 900, { o: d1 }); put(T.tue, 1620, 900, { o: d2 });
  put(T.be, 960, 120, { o: show(V[1] + 15.3, V[2] - 0.3) }); put(T.why, 960, 960, { o: show(V[2] + 4.8, V[3] - 0.4) });
  // the trap: a day for each group; the day taken out, the groups go with it
  const w = [show(V[3] + 1.4, V[4] - 0.4), show(V[3] + 4.2, V[4] - 0.4)], join = mov(t, V[3] + 9.4, 1.2);
  [[560, HEAL], [1360, SICK]].forEach(([x, c], k) => {
    for (let i = 0; i < 6; i++) tube(g, L(x, 960, join * 0.42) + (i % 3 - 1) * 110, 420 + Math.floor(i / 3) * 170, 140, mix(c, "#8a939d", join), w[k]);
    put([T.d1, T.d2][k], L(x, 960, join * 0.42), 240, { o: w[k] * (1 - join) }); put([T.h, T.s][k], L(x, 960, join * 0.42), 740, { o: dec(t, V[3] + [2.0, 4.6][k], 0.5) * w[k] * (1 - join) });
  });
  put(T.eq, 960, 850, { o: show(V[3] + 6.3, V[4] - 0.4) }); put(T.gone, 960, 940, { o: show(V[3] + 9.2, V[4] - 0.4) });
  T.q.forEach((e, i) => put(e, 960, 400 + i * 130, { o: show(V[4] + [1.6, 2.5, 3.2][i], END) }));
}

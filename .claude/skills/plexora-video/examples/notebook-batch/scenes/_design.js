// ================================ the batch column, and the study ===================================
// Narration h01 at 0.5, h02 at DT[4]
const DT = [2.3, 4.4, 9.6, 0, 14.6, 17.0, 22.4], DO = 28.2;
function buildDesign() {
  T.g = over();
  T.c = [["The slide, the run, the day", "What the lab did differently", "keep", "First choice"], ["The sample", "When you know nothing more", "keep", "If that's all you have"], ["The group you compare", "Healthy or sick, treated or not", "out", "Never"]].map(([a, b, c, d]) => ({ a: lbl("call", a), b: lbl("name", b), c: lbl("tag " + c, d) }));
  T.two = [["Both groups on every slide", "The two can be told apart", "keep"], ["Each group on its own slide", "No method can tell them apart", "out"]].map(([a, b, c]) => ({ a: lbl("call", a), b: lbl("tag " + c, b) }));
  T.k = [["Healthy", HEAL], ["Sick", SICK]].map(([a]) => lbl("name", a));
}
function slide(g, x, y, cols, a) {
  if (a <= 0) return; g.save(); g.globalAlpha = a; g.beginPath(); g.roundRect(x, y, 190, 420, 14); g.fillStyle = "rgba(255,255,255,0.06)"; g.fill(); g.strokeStyle = "rgba(255,255,255,0.32)"; g.lineWidth = 2; g.stroke();
  cols.forEach((c, i) => { g.beginPath(); g.ellipse(x + 95, y + 70 + i * 94, 54, 34, 0.25 * (i % 2 ? 1 : -1), 0, 7); g.fillStyle = c; g.fill(); }); g.restore();
}
function design(t) {
  const g = T.g, out = 1 - acc(t, DO, 0.4), one = 1 - acc(t, DT[4] - 0.5, 0.35), w = dec(t, DT[4], 0.5) * out; cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  T.c.forEach((q, i) => { const y = 260 + i * 240, a = one * out, s = [DT[0], DT[1], DT[2]][i]; put(q.a, 300, y, { ax: 0, o: dec(t, s, 0.5) * a }); put(q.b, 300, y + 66, { ax: 0, o: dec(t, s + 0.3, 0.5) * a }); put(q.c, 1620, y + 20, { ax: 1, o: dec(t, s + 0.6, 0.5) * a }); });
  const a1 = dec(t, DT[5], 0.6) * w, a2 = dec(t, DT[6], 0.6) * w, H = HEAL, Q = SICK;
  [[H, Q, H, Q], [Q, H, Q, H], [H, Q, H, Q]].forEach((c, i) => slide(g, 180 + i * 230, 300, c, a1)); [[H, H, H, H], [Q, Q, Q, Q], [H, H, H, H]].forEach((c, i) => slide(g, 1080 + i * 230, 300, c, a2));
  put(T.two[0].a, 505, 210, { o: a1 }); put(T.two[0].b, 505, 810, { o: dec(t, DT[5] + 3.0, 0.5) * w }); put(T.two[1].a, 1405, 210, { o: a2 }); put(T.two[1].b, 1405, 810, { o: dec(t, DT[6] + 2.0, 0.5) * w });
  T.k.forEach((e, i) => { circle(g, 820 + i * 180, 960, 13, { fill: [H, Q][i], a: a1 }); put(e, 846 + i * 180, 960, { ax: 0, o: a1 }); });
}

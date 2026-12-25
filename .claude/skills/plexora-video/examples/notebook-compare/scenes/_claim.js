// ================================ how few is too few, and what may be said ===================================
// Narration i03 i04 at 0.5, 10.6. The smallest two-sided p of a rank test, n against n: 2 / C(2n, n)
const CT = { dots: 0.8, p: 4.6, rest: 6.6, says: 10.3, s1: 12.2, y1: 15.6, s2: 16.6, n2: 19.2, s3: 21.0, n3: 23.4, out: 26.6 };
function buildClaim() {
  T.t = lbl("call", "Three against three"); T.big = lbl("big", "0.1"); T.bs = lbl("name", "the smallest p you can get"); T.bs.style.color = "#9aa4ae";
  T.tab = [["4 against 4", "0.03"], ["5 against 5", "0.008"]].map(([a, b]) => ({ a: lbl("name", a), b: lbl("name", b) }));
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("Deficient tumors have more CD8 T cells.", "Yes, in these patients", "keep"), say("The missing repair brings the T cells in.", "No, not tested", "out"), say("The distances are the same.", "No, we couldn't tell", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "52px"; });
}
function claim(t) {
  const g = cx, a = 1 - acc(t, CT.says - 0.4, 0.4), out = 1 - acc(t, CT.out, 0.4); g.clearRect(0, 0, 1920, 1080);
  put(T.t, 960, 160, { o: dec(t, 0.3, 0.6) * a });
  [[0, "#8fa0b5", [760, 700, 735]], [1, "#e9c25a", [330, 390, 355]]].forEach(([k, c, ys]) => ys.forEach((y, i) => circle(g, 430 + k * 330 + (i - 1) * 56, y, 24 * dec(t, CT.dots + k * 0.4 + i * 0.1, 0.5), { fill: c, a })));
  line(g, 330, 850, 860, 850, "#4d535c", 1.5, dec(t, 0.6, 0.5) * a);
  put(T.big, 1340, 420, { o: dec(t, CT.p, 0.5) * a }); put(T.bs, 1340, 530, { o: dec(t, CT.p + 0.4, 0.5) * a });
  T.tab.forEach((q, i) => { const o = dec(t, CT.rest + i * 0.35, 0.5) * a, y = 660 + i * 62; put(q.a, 1190, y, { ax: 0, o }); put(q.b, 1490, y, { ax: 1, o }); });
  T.s.forEach((q, i) => { const y = 330 + i * 190, o = dec(t, [CT.s1, CT.s2, CT.s3][i], 0.6) * out; put(q.a, 300, y, { ax: 0, o }); put(q.b, 300, y + 72, { ax: 0, o: dec(t, [CT.y1, CT.n2, CT.n3][i], 0.5) * out }); });
}

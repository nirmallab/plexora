// ================================ what may be said, and the line that moves ===================================
// Narration h02 h03 at 0.5, 16.2
const CT = { s1: 2.2, y1: 5.2, s2: 7.3, n2: 8.8, s3: 10.3, n3: 13.1, line: 15.9, move: 18.4, spot: 22.6, out: 25.9 };
const CX = (i) => 960 + (i - 16.5) * 44;                         // where the line stands between patient i-1 and i, fewest T cells first
const BEST = D.cuts.reduce((a, b) => (b.p < a.p ? b : a)), PATH = [17, 7, 10, 8, 14, 23, 28, BEST.at];      // the median, then a search
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("More B cells and CD8 T cells went with the cancer staying away.", "Yes, in these patients", "keep"), say("The T cells stopped it.", "No, not tested", "out"), say("It would work for the next patient.", "No, that takes new patients", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "50px"; });
  T.t = lbl("call", "33 patients, from the fewest CD8 T cells to the most"); T.t.style.fontSize = "46px"; T.lo = lbl("name", "Low"); T.hi = lbl("name", "High"); T.p = lbl("big", ""); T.ps = lbl("name", "p, not corrected for looking"); T.ps.style.color = GREY;
  T.k = [["Came back", BACK], ["Did not", CLEAR]].map(([a, c]) => lbl("sub", `<span style="display:inline-block;width:18px;height:18px;border-radius:9px;background:${c};margin-right:12px;vertical-align:-1px"></span>${a}`));
}
function claim(t) {
  const g = cx, gone = 1 - acc(t, CT.line - 0.5, 0.4), out = 1 - acc(t, CT.out, 0.4); g.clearRect(0, 0, 1920, 1080);
  T.s.forEach((q, i) => { const y = 330 + i * 190; put(q.a, 240, y, { ax: 0, o: dec(t, [CT.s1, CT.s2, CT.s3][i], 0.6) * gone }); put(q.b, 240, y + 74, { ax: 0, o: dec(t, [CT.y1, CT.n2, CT.n3][i], 0.5) * gone }); });
  const o = dec(t, CT.line, 0.6) * out, seg = (CT.spot - CT.move) / (PATH.length - 1), u = Math.max(0, Math.min(PATH.length - 1, (t - CT.move) / seg)), k = Math.floor(u), f = MOV(cl((u - k) * 1.35));
  const x = k >= PATH.length - 1 ? CX(PATH[k]) : L(CX(PATH[k]), CX(PATH[k + 1]), f), i = Math.round((x - 960) / 44 + 16.5), cut = D.cuts.find((c) => c.at === Math.max(5, Math.min(28, i))), hit = mov(t, CT.spot, 0.4);
  put(T.t, 960, 170, { o });
  D.patients.forEach((p, j) => circle(g, CX(j) + 22, 470, 18 * dec(t, CT.line + j * 0.015, 0.5), { fill: p.back ? BACK : CLEAR, a: out }));
  line(g, x, 380, x, 560, mix("#eef1f4", GOLD, hit), 4, o); put(T.lo, x - 26, 350, { ax: 1, o }); put(T.hi, x + 26, 350, { ax: 0, o });
  T.p.textContent = cut.p < 0.01 ? cut.p.toFixed(4) : cut.p.toFixed(cut.p < 0.1 ? 3 : 2); T.p.style.color = mix("#eef1f4", GOLD, hit); put(T.p, 960, 740, { o }); put(T.ps, 960, 840, { o });
  T.k.forEach((e, j) => put(e, 860 + j * 220, 950, { o }));
}

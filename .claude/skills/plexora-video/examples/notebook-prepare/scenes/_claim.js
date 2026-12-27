// ================================ what may be believed ===================================
// Narration h01 h02 h03 at HV; the times are when each line, and its answer, is said
const HV = [0.5, 12.4, 27.2], CT = [[1.5, 4.7], [6.0, 9.6]].map((q) => q.map((v) => v + HV[0])).concat([[0.0, 3.0], [5.3, 8.6]].map((q) => q.map((v) => v + HV[1]))), CO = HV[2] - 0.4, HO = 34.6;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("Cells that sit together have similar genes.", "Yes, mostly", "keep"), say("Islands far apart are very different.", "No. That changes with the seed", "out"),
    say("The biggest island matters most.", "No. It just has more cells", "out"), say("The groups look different, so the disease did it.", "No. Go back to the numbers, and count patients", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "50px"; }); T.g = over();
  T.f = ["Counts", "log layer", "The web", "The map"].map((x) => lbl("call", x)); T.r = [null, "Find markers", "Clustering", null].map((x) => x && lbl("chip", x));
}
function claim(t) {
  const g = T.g; cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4), end = 1 - acc(t, HO, 0.4);
  T.s.forEach((q, i) => { const y = 220 + i * 190; put(q.a, 220, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 220, y + 74, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
  T.f.forEach((e, i) => { const a = dec(t, HV[2] + 0.1 + i * 0.18, 0.5) * end, x = 300 + i * 440; put(e, x, 440, { o: a }); if (i) line(g, x - 285, 446, x - 155, 446, "#59626d", 4, a); });
  [[2, 1.0], [1, 2.4]].forEach(([i, at]) => { const a = dec(t, HV[2] + at, 0.5) * end, x = 300 + i * 440; line(g, x, 500, x, 590, GOLD, 4, a); put(T.r[i], x, 630, { o: a }); });
}

// ================================ a sample cut in two ===================================
// Narration d03 at 0.5: "So should it be a hundred? No (2.2). ... cut it in two (5.6). ... no batch effect (9.6). ... 69 and 96 (14.0). So fifty-seven is a step up (15.4). ... The lab, or them (20.3)."
const HB = [2.4, 5.4, 7.2, 9.6, 12.8, 15.7, 20.3], HO = 23.7, AX = 1010, AW = 720, pos = (v) => AX + AW * v / 100;
function buildHalves() {
  T.g = over(); T.a = lbl("call", "One sample, cut in two"); T.b = lbl("name", "The same person, the same run"); T.l = lbl("name", "Left"); T.r = lbl("name", "Right"); T.l.style.color = MON; T.r.style.color = TUE;
  T.h = lbl("call", "How mixed the two halves are"); T.t = [0, 25, 50, 75, 100].map((v) => lbl("sub", `${v}%`)); T.lo = lbl("name", `${Math.round(Math.min(...Object.values(D.halves)))}%`); T.hi = lbl("name", `${Math.round(Math.max(...Object.values(D.halves)))}%`);
  T.n = lbl("sub", "One dot, one of our nine samples"); T.o = lbl("name gold", `Our samples, corrected: ${D.strength[2].mixing}%`); T.q = lbl("call gold", "The lab, or the people?");
}
function halvesR(t) {
  const g = T.g, out = 1 - acc(t, HO, 0.4), S = 760, x0 = 110, y0 = 150 + (1 - D.halfSize[1]) * S / 2; cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  const a = dec(t, 0.2, 0.8) * out, c = mov(t, HB[1], 0.9), gap = 26 * mov(t, HB[1], 0.9);
  for (const p of D.half) { g.globalAlpha = a * 0.85; g.fillStyle = mix("#7a838d", p[2] ? TUE : MON, c); g.beginPath(); g.arc(x0 + p[0] * S + (p[2] ? gap : -gap), y0 + p[1] * S, 2.3, 0, 7); g.fill(); } g.globalAlpha = 1;
  put(T.a, 110, 110, { ax: 0, o: dec(t, HB[0] + 1.6, 0.5) * out }); put(T.l, x0 + S * D.halfSize[0] * 0.25, 985, { o: c * out }); put(T.r, x0 + S * D.halfSize[0] * 0.75, 985, { o: c * out }); put(T.b, 1010, 330, { ax: 0, o: dec(t, HB[2], 0.5) * out });
  const s = dec(t, HB[3] + 1.4, 0.6) * out, y = 640; put(T.h, AX, 440, { ax: 0, o: s }); line(g, AX, y, AX + AW, y, "#59626d", 6, s); T.t.forEach((e, i) => { line(g, pos(i * 25), y - 9, pos(i * 25), y + 9, "#59626d", 3, s); put(e, pos(i * 25), y + 44, { o: s }); });
  Object.values(D.halves).forEach((v, i) => circle(g, pos(v), y, 15, { fill: "#dfe5ec", stroke: "#050607", w: 3, a: dec(t, HB[4] + i * 0.08, 0.4) * out }));
  const vs = Object.values(D.halves); put(T.lo, pos(Math.min(...vs)), y - 56, { o: dec(t, HB[4] + 1.2, 0.4) * out }); put(T.hi, pos(Math.max(...vs)), y - 56, { o: dec(t, HB[4] + 2.2, 0.4) * out }); put(T.n, AX, y + 104, { ax: 0, o: dec(t, HB[4] + 0.6, 0.4) * out });
  const v = D.strength[2].mixing, o = dec(t, HB[5], 0.5) * out; line(g, pos(v), y + 78, pos(v), y + 210, GOLD, 4, 0); circle(g, pos(v), y + 190, 15, { fill: GOLD, a: o }); put(T.o, pos(v) - 30, y + 190, { ax: 1, o }); put(T.q, AX, y + 300, { ax: 0, o: dec(t, HB[6], 0.5) * out });
}

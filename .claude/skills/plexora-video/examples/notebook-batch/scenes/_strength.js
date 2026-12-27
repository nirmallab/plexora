// ================================ three strengths ===================================
// Narration f02 at 0.5, f03 after it. FT: the mixing's three points, the IgA line, its two numbers, the advice, ComBat
const FT = [0.9, 2.5, 3.9, 4.8, 8.4, 10.8, 14.2, 15.1], FO = 35.5, CB = [21.2, 23.6, 25.6], FX = [330, 700, 1070, 1440], FY = (v) => 860 - 6.2 * v, IGA = "#f08fb0";
function buildStrength() {
  T.g = over(); T.t = [0, 25, 50, 75, 100].map((v) => lbl("sub", `${v}%`));
  T.x = [["Before", ""], ["0", "the gentlest"], ["2", "where it starts"], ["10", "the strongest"]].map(([a, b]) => ({ a: lbl("call", a), b: lbl("name", b) })); T.ms = lbl("name", "Mixing strength");
  T.m = D.strength.map((q) => lbl("num gold", `${q.mixing}%`)); T.o = D.strength.map((q) => lbl("num", `${q.own}%`)); [...T.m, ...T.o].forEach((e) => { e.style.fontSize = "54px"; }); T.o.forEach((e) => { e.style.color = IGA; });
  T.cx = lbl("call", "ComBat"); T.cn = [lbl("num gold", `${D.combat.mixing}%`), lbl("num", `${D.combat.own}%`)]; T.cn.forEach((e) => { e.style.fontSize = "54px"; }); T.cn[1].style.color = IGA;
  T.lm = lbl("call gold", "Mixing"); T.lo = lbl("call", "IgA cells beside their own kind"); T.lo.style.color = IGA; T.lm.style.fontSize = T.lo.style.fontSize = "44px";
}
function strength(t) {
  const g = T.g, out = 1 - acc(t, FO, 0.4), P = D.strength; cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080); const a = dec(t, 0.2, 0.6) * out;
  T.t.forEach((e, i) => { line(g, 230, FY(i * 25), 1560, FY(i * 25), "#262c34", 2, a); put(e, 200, FY(i * 25), { ax: 1, o: a }); });
  T.x.forEach((q, i) => { put(q.a, FX[i], 930, { o: a }); put(q.b, FX[i], 990, { o: a }); }); put(T.ms, 1070, 1044, { o: a });
  const run = (key, at, col, up, els) => P.forEach((q, i) => {
    const e = mov(t, at[i], 0.6), y = FY(q[key]); if (i) { const p = FY(P[i - 1][key]); line(g, FX[i - 1], p, L(FX[i - 1], FX[i], e), L(p, y, e), col, 7, e > 0 ? out : 0); }
    circle(g, FX[i], y, 15 * dec(t, at[i] + (i ? 0.45 : 0), 0.3), { fill: col, a: out }); put(els[i], FX[i], y + (i ? up : -up), { o: dec(t, at[i] + (i ? 0.45 : 0), 0.4) * out });
  });
  run("mixing", [FT[0], FT[1], FT[2], FT[3]], GOLD, -52, T.m); run("own", [FT[4], FT[5], FT[6], FT[7]], IGA, 54, T.o);
  // ComBat, the same two numbers in a place of their own
  const cb = dec(t, CB[0], 0.5) * out; line(g, 1625, 200, 1625, 990, "#3a4350", 2, cb); put(T.cx, 1760, 930, { o: cb });
  [["mixing", GOLD], ["own", IGA]].forEach(([k, c], i) => { const up = D.combat[k] > D.combat[i ? "mixing" : "own"] ? -52 : 54, o = dec(t, CB[1 + i], 0.4) * out, y = FY(D.combat[k]); circle(g, 1760, y, 15, { fill: c, a: o }); put(T.cn[i], 1760, y + up, { o }); });
  put(T.lm, 230, 100, { ax: 0, o: dec(t, FT[0], 0.4) * out }); put(T.lo, 460, 100, { ax: 0, o: dec(t, FT[4], 0.4) * out });
}
// ================================ never compare on corrected values ===================================
// Narration g04 at 0.5: the gene, the original, after ComBat, the rule
const GT = [4.0, 8.6, 15.4, 20.4], GO = 23.2;
function buildFlip() {
  T.g = over(); T.w = lbl("call", "What if you compare the corrected values?"); T.h = lbl("call", "IGHG1, the gene of IgG"); T.hs = lbl("name", "In the IgG plasma cells. Each dot is one person, higher is more");
  T.p = ["The original values", "After ComBat"].map((x) => lbl("call", x)); T.k = [0, 1].map(() => ["Healthy", "Crohn's and colitis"].map((x) => lbl("name", x))); T.r = lbl("call gold", "Compare on the original values");
}
function flip(t) {
  const g = T.g, out = 1 - acc(t, GO, 0.4); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  put(T.w, 960, 500, { o: dec(t, 0.4, 0.5) * (1 - acc(t, GT[0] - 0.5, 0.35)) }); put(T.h, 960, 110, { o: dec(t, GT[0], 0.5) * out }); put(T.hs, 960, 176, { o: dec(t, GT[0] + 1.0, 0.5) * out }); put(T.r, 960, 1000, { o: dec(t, GT[3], 0.5) * out });
  const top = Math.max(...["before", "after"].flatMap((k) => D.flip[k].map((q) => q[2]))) * 1.08, Y = (v) => 830 - 520 * v / top;
  ["before", "after"].forEach((k, j) => {
    const x0 = 220 + j * 860, a = dec(t, GT[1 + j], 0.6) * out, f = dec(t, GT[0] + 1.6 + j * 0.3, 0.6) * out; put(T.p[j], x0 + 310, 260, { o: f }); line(g, x0, 830, x0 + 620, 830, "#59626d", 3, f);
    [["Healthy"], ["Colitis", "Crohns"]].forEach((of, i) => {
      const v = D.flip[k].filter((q) => of.includes(q[1])).map((q) => q[2]).sort((p, q) => p - q), m = v.length % 2 ? v[(v.length - 1) / 2] : (v[v.length / 2 - 1] + v[v.length / 2]) / 2, x = x0 + 160 + i * 300, e = dec(t, GT[1 + j] + 0.5 + i * 0.3, 0.6), c = [HEAL, SICK][i];
      line(g, x - 70, Y(m * e), x + 70, Y(m * e), c, 7, a); v.forEach((q, n) => circle(g, x + (n - (v.length - 1) / 2) * 24, Y(q * e), 12, { fill: c, stroke: "#050607", w: 2.5, a })); put(T.k[j][i], x, 876, { o: f });
    });
  });
}

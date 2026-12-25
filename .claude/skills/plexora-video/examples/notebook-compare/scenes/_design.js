// ================================ pairs of samples, and a second difference ===================================
// Narration h01-h03 at 0.5, 10.4, 19.6. The before and after values are made up, and say so; the study's counts are real.
const DT = { dots: 0.9, link: 6.2, up: 13.6, study: 19.2, right: 23.0, ask: 29.4, out: 33.0 };
const BEFORE = [2.1, 3.0, 3.6, 4.4, 5.2, 6.1, 7.0, 7.8], AFTER = [3.2, 4.3, 4.7, 5.9, 4.8, 7.6, 8.1, 9.2];
function buildDesign() {
  T.b = lbl("name", "Before"); T.a = lbl("name", "After"); T.ex = lbl("sub", "Example data"); T.up = lbl("call", "7 of 8 go up");
  T.rows = [["Deficient", "dMMR"], ["Proficient", "pMMR"]].map(([p, q]) => ({ a: lbl("name", p), b: lbl("sub", q) }));
  T.cl = lbl("name", "Left side"); T.cr = lbl("name", "Right side"); T.q = lbl("call gold", "The repair, or the side?");
  T.cn = {}; for (const m of ["dMMR", "pMMR"]) for (const s of ["Left", "Right"]) T.cn[m + s] = lbl("num", String(D.patients.filter((p) => p.mmr === m && p.side === s).length));
}
function design(t) {
  const g = cx, gone = 1 - acc(t, DT.study - 0.4, 0.4), Y = (v) => 860 - v * 66; g.clearRect(0, 0, 1920, 1080);
  const o = dec(t, 0.3, 0.5) * gone;
  put(T.b, 700, 935, { o }); put(T.a, 1220, 935, { o }); put(T.ex, 960, 1010, { o }); put(T.up, 960, 150, { o: dec(t, DT.up + 0.3, 0.6) * gone });
  if (gone > 0) {
    const link = mov(t, DT.link, 1.0), up = mov(t, DT.up, 0.7);
    line(g, 560, 885, 1360, 885, "#4d535c", 1.5, o);
    BEFORE.forEach((v, i) => { const w = AFTER[i], y1 = Y(v), y2 = Y(w), e = cl(link * 1.8 - i * 0.1); if (e > 0) line(g, 700, y1, L(700, 1220, e), L(y1, y2, e), w > v ? mix("#6b7480", "#e9c25a", up) : "#6b7480", w > v ? 3 + up : 3, gone); });
    BEFORE.forEach((v, i) => { circle(g, 700, Y(v), 17 * dec(t, DT.dots + i * 0.05, 0.5), { fill: "#8fa0b5", a: gone }); circle(g, 1220, Y(AFTER[i]), 17 * dec(t, DT.dots + 0.5 + i * 0.05, 0.5), { fill: "#5fc2a6", a: gone }); });
  }
  const on = dec(t, DT.study, 0.6) * (1 - acc(t, DT.out, 0.4)); if (on <= 0) { [T.cl, T.cr, T.q, ...T.rows.flatMap((r) => [r.a, r.b]), ...Object.values(T.cn)].forEach((e) => put(e, 0, -200, { o: 0 })); return; }
  const lit = mov(t, DT.right, 0.6), XS = { Left: 800, Right: 1380 }, YS = { dMMR: 380, pMMR: 640 };
  put(T.cl, XS.Left, 230, { o: on }); put(T.cr, XS.Right, 230, { o: on });
  T.rows.forEach((r, i) => { const y = i ? YS.pMMR : YS.dMMR; put(r.a, 420, y - 16, { ax: 1, o: on }); put(r.b, 420, y + 22, { ax: 1, o: on }); });
  line(g, 460, 505, 1700, 505, "#333a44", 1.5, on);
  for (const m of ["dMMR", "pMMR"]) for (const s of ["Left", "Right"]) {
    const list = D.patients.filter((p) => p.mmr === m && p.side === s), big = (m === "dMMR") === (s === "Right"), W = 7;
    list.forEach((p, i) => { const r = Math.floor(i / W), n = Math.min(W, list.length - r * W), rows = Math.ceil(list.length / W), x = XS[s] - 60 + ((i % W) - (n - 1) / 2) * 52, y = YS[m] + (r - (rows - 1) / 2) * 52; circle(g, x, y, 19 * dec(t, DT.study + 0.3 + i * 0.03, 0.5), { fill: HUE[m], a: on * L(1, big ? 1 : 0.35, lit) }); });
    put(T.cn[m + s], XS[s] + 190, YS[m], { o: on * dec(t, DT.study + 0.9, 0.5) * L(1, big ? 1 : 0.45, lit), s: 0.8 });
  }
  put(T.q, 960, 880, { o: dec(t, DT.ask, 0.6) * on });
}

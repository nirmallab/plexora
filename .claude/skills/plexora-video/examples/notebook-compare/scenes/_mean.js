// ================================ an average hides seven cells in a hundred ===================================
// Narration d03 at 0.5
const MT = { grid: 0.4, avg: 2.4, seven: 3.9, rest: 6.2, count: 9.4, out: 12.6 };
const SEVEN = [13, 27, 34, 58, 62, 81, 96];
function buildMean() {
  T.g = lbl("name", "100 cells"); T.s = lbl("call", "7 CD8 T cells"); T.s.style.color = "#e0484d";
  T.a = lbl("call", "Their average"); T.an = lbl("sub", "All 100 cells, mixed"); T.c = lbl("call", "Their count"); T.cn = lbl("sub", "Only the cells you asked about");
}
function mean(t) {
  const g = cx, out = 1 - acc(t, MT.out, 0.4), hit = mov(t, MT.seven, 0.6), fade = mov(t, MT.count, 0.7), pour = mov(t, MT.rest, 1.4); g.clearRect(0, 0, 1920, 1080);
  put(T.g, 560, 210, { o: dec(t, MT.grid, 0.6) * out * (1 - acc(t, MT.seven - 0.35, 0.35)) }); put(T.s, 560, 205, { o: dec(t, MT.seven + 0.05, 0.6) * out });
  for (let i = 0; i < 100; i++) {
    const x = 560 + ((i % 10) - 4.5) * 58, y = 570 + (Math.floor(i / 10) - 4.5) * 58, on = SEVEN.includes(i), r = 21 * dec(t, MT.grid + (i % 10 + Math.floor(i / 10)) * 0.03, 0.5);
    circle(g, x, y, on ? r * L(1, 1.15, hit) : r, { fill: on ? mix("#5b6878", "#e0484d", hit) : "#5b6878", a: out * (on ? 1 : L(1, 0.35, fade)) });
  }
  // the average: one circle that has every cell's colour in it, 7 red in 100
  const o = dec(t, MT.avg, 0.6) * out;
  put(T.a, 1180, 340, { ax: 0, o: o * L(1, 0.5, fade) }); put(T.an, 1180, 392, { ax: 0, o: o * L(1, 0.5, fade) });
  circle(g, 1080, 362, 62 * dec(t, MT.avg, 0.6), { fill: mix("#5b6878", "#e0484d", 0.07 * pour), a: out * L(1, 0.5, fade) });
  // the count: the seven themselves
  const k = dec(t, MT.count, 0.6) * out;
  put(T.c, 1180, 690, { ax: 0, o: k }); put(T.cn, 1180, 742, { ax: 0, o: k });
  SEVEN.forEach((_, i) => { const q = i ? [Math.cos((i - 1) * Math.PI / 3) * 42, Math.sin((i - 1) * Math.PI / 3) * 42] : [0, 0]; circle(g, 1080 + q[0], 712 + q[1], 19 * dec(t, MT.count + i * 0.06, 0.5), { fill: "#e0484d", a: out }); });
}

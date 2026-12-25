// ================================ one test, then the pairs ===================================
// Narration f01-f03 at 0.5, 8.4, 17.3
const PT = { split: 2.6, nodes: 8.9, lines: 10.4, six: 13.6, one: 18.6, all: 20.2, two: 22.6, gone: 27.9 };
const ring6 = (n, r, x, y) => Array.from({ length: n }, (_, i) => [x + r * Math.cos(-Math.PI / 2 + i * 2 * Math.PI / n), y + r * Math.sin(-Math.PI / 2 + i * 2 * Math.PI / n)]);
const G3 = ["#8fa0b5", "#5fc2a6", "#e9c25a"];
function buildPairs() {
  T.c2 = columns("mmr"); T.c3 = columns("group");
  T.h = lbl("call", "Three groups");
  T.g = ORDER.group.map((name) => ({ a: lbl("name", SAY[name][0]), b: lbl("sub", SAY[name][1]), n: lbl("num", String(D.patients.filter((p) => p.group === name).length)) }));
  T.np = lbl("num", "3"); T.nl = lbl("name", "pairs"); T.ng = lbl("name", "3 groups"); T.ng6 = lbl("name", "6 groups"); T.np6 = lbl("num", "15");
  T.s1 = lbl("call", "1&ensp;One test"); T.s1b = lbl("name", "Does anything stand out?"); T.s2 = lbl("call", "2&ensp;Then the pairs"); T.s2b = lbl("name", "Which groups are they?");
  [T.s1b, T.s2b].forEach((e) => { e.style.color = "#9aa4ae"; });
}
function pairs(t) {
  const g = cx; g.clearRect(0, 0, 1920, 1080);
  const a = 1 - acc(t, PT.nodes - 0.4, 0.4), sp = mov(t, PT.split, 1.2), out = 1 - acc(t, PT.gone, 0.4);
  put(T.h, 960, 150, { o: dec(t, 0.3, 0.6) * a });
  D.patients.forEach((p, i) => {
    const u = T.c2.at[p.id], v = T.c3.at[p.id], x = L(u[0], v[0], sp), y = L(u[1], v[1], sp), s = 44 * dec(t, 0.2 + i * 0.015, 0.6);
    g.globalAlpha = a; g.fillStyle = mix(HUE[p.mmr], hexOf(HUE[p.group]), sp); g.beginPath(); g.roundRect(x - s / 2, y - s / 2, s, s, 22); g.fill(); g.globalAlpha = 1;
  });
  T.g.forEach((q, i) => { const o = dec(t, PT.split + 0.8 + i * 0.2, 0.5) * a, x = T.c3.xs[i]; put(q.a, x, 340, { o }); put(q.b, x, 376, { o }); put(q.n, x, 800, { o }); });
  // three nodes and their pairs, then six
  const n3 = ring6(3, 170, 960, 500), n6 = ring6(6, 210, 960, 480), to6 = mov(t, PT.six, 1.0), off = 1 - acc(t, PT.one - 0.5, 0.4), on = dec(t, PT.nodes, 0.5) * off;
  if (on > 0) {
    const at = (i) => (i < 3 ? [L(n3[i][0], n6[i * 2][0], to6), L(n3[i][1], n6[i * 2][1], to6)] : [L(960, n6[(i - 3) * 2 + 1][0], to6), L(490, n6[(i - 3) * 2 + 1][1], to6)]);
    let k = 0;
    for (let i = 0; i < 6; i++) for (let j = i + 1; j < 6; j++) {
      const first = i < 3 && j < 3, e = first ? mov(t, PT.lines + (i + j - 1) * 0.35, 0.5) : mov(t, PT.six + 0.7 + (k++) * 0.07, 0.4), [x1, y1] = at(i), [x2, y2] = at(j);
      if (e > 0) line(g, x1, y1, x1 + (x2 - x1) * e, y1 + (y2 - y1) * e, "#e9c25a", 3, 0.75 * on);
    }
    for (let i = 0; i < 6; i++) { const [x, y] = at(i), r = 34 * (i < 3 ? 1 : to6); if (r > 0.5) { circle(g, x, y, r + 7, { fill: "#050607", a: on }); circle(g, x, y, r, { fill: i < 3 ? G3[i] : ["#b99be0", "#ff8f6b", "#1FA8C9"][i - 3], a: on }); } }
  }
  const swap = mov(t, PT.six + 0.5, 0.5);
  put(T.ng, 960, 180, { o: on * (1 - swap) }); put(T.ng6, 960, 180, { o: on * swap });
  put(T.np, 930, 812, { ax: 1, o: dec(t, PT.lines + 0.4, 0.5) * on * (1 - swap) }); put(T.np6, 930, 812, { ax: 1, o: on * dec(t, PT.six + 1.6, 0.5) }); put(T.nl, 954, 824, { ax: 0, o: dec(t, PT.lines + 0.4, 0.5) * on });
  // the two steps
  const s1 = dec(t, PT.one, 0.6) * out, s2 = dec(t, PT.two, 0.6) * out, A = ring6(3, 130, 520, 580), B2 = ring6(3, 130, 1400, 580);
  put(T.s1, 520, 240, { o: s1 }); put(T.s1b, 520, 318, { o: dec(t, PT.all, 0.5) * out }); put(T.s2, 1400, 240, { o: s2 }); put(T.s2b, 1400, 318, { o: dec(t, PT.two + 1.2, 0.5) * out });
  if (s1 > 0) { const e = mov(t, PT.all, 0.9); g.globalAlpha = out; g.strokeStyle = "#e9c25a"; g.lineWidth = 3.5; g.beginPath(); g.arc(520, 580, 200, -Math.PI / 2, -Math.PI / 2 + 6.2832 * e); g.stroke(); g.globalAlpha = 1; A.forEach(([x, y], i) => circle(g, x, y, 36, { fill: G3[i], a: s1 })); }
  if (s2 > 0) {
    [[0, 1], [1, 2], [0, 2]].forEach(([i, j], k) => { const e = mov(t, PT.two + 0.5 + k * 0.3, 0.5), hit = k === 2 ? mov(t, PT.two + 2.4, 0.5) : 0; if (e > 0) line(g, B2[i][0], B2[i][1], L(B2[i][0], B2[j][0], e), L(B2[i][1], B2[j][1], e), mix("#6b7480", "#e9c25a", hit), 3 + 4 * hit, out); });
    B2.forEach(([x, y], i) => { circle(g, x, y, 43, { fill: "#050607", a: s2 }); circle(g, x, y, 36, { fill: G3[i], a: s2 }); });
  }
}

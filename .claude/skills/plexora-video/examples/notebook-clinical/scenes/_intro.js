// ================================ opening ===================================
// Narration a01-a04 at 3.2, 9.1, 19.2, 27.3
const AT = { ttl: 0.3, dots: 2.9, n: 9.5, back: 14.2, died: 17.2, two: 22.4, yes: 24.0, soon: 25.8, cells: 29.6, out: 32.9 };
const GRID = P.map((_, i) => [960 + ((i % 11) - 5) * 110, 400 + Math.floor(i / 11) * 110]);
const SIDE = (() => { const n = { true: 0, false: 0 }, W = 6; return P.map((p) => { const k = n[p.back]++; return [(p.back ? 620 : 1340) + ((k % W) - (Math.min(W, (p.back ? 23 : 10)) - 1) / 2) * 74, 420 + Math.floor(k / W) * 74]; }); })();
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Outcomes and survival")}</div></div>`));
  T.n = [["33", "patients", "#eef1f4"], ["23", "cancer came back", BACK], ["12", "died", "#eef1f4"]].map(([a, b, c]) => { const n = lbl("num", a); n.style.color = c; const w = lbl("name", b); w.style.color = GREY; return { n, a: w }; });
  T.q1 = lbl("call", "Did it come back?"); T.q2 = lbl("call", "How soon?"); T.q3 = lbl("call gold", "And is it really the cells?");
  T.y = [["Yes", "23", BACK], ["No", "10", CLEAR]].map(([a, b, c]) => { const h = lbl("name", a), n = lbl("num", b); n.style.color = c; return { h, n }; });
}
function intro(t) {
  const g = cx, out = 1 - acc(t, AT.out, 0.4), go = acc(t, 2.7, 0.5); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.6); put(T.ttl, 960, 510);
  const hue = (i) => mov(t, AT.back + i * 0.03, 0.4), split = mov(t, AT.yes, 1.0), lanes = mov(t, AT.soon, 1.2), dim = L(1, 0.3, mov(t, AT.cells, 0.6)), ring = (i) => mov(t, AT.died + i * 0.02, 0.4) * (1 - split);
  P.forEach((p, i) => {
    const on = dec(t, AT.dots + 0.3 + i * 0.035, 0.6), [x0, y0] = GRID[i], [x1, y1] = SIDE[i], c = mix(PLAIN, p.back ? BACK : CLEAR, p.back ? hue(i) : split);
    const x = L(L(x0, x1, split), at(p.days), lanes), y = L(L(y0, y1, split), lane(i), lanes), a = on * out * dim;
    if (lanes > 0) line(g, L(x, LX, lanes), y, x, y, c, 4, a * lanes * 0.75);
    circle(g, x, y, L(L(34, 25, split), p.back ? 7 : 0.1, lanes) * on, { fill: c, a });
    if (!p.back && lanes > 0.5) line(g, x, y - 8, x, y + 8, c, 3.5, a * (lanes - 0.5) * 2);
    if (p.died) circle(g, x, y, 42, { stroke: "#eef1f4", w: 3, a: a * ring(i) });
  });
  axis(g, lanes * out * dim);
  const o3 = out * (1 - acc(t, AT.yes - 0.5, 0.35));
  T.n.forEach((q, i) => { const o = dec(t, [AT.n, AT.back, AT.died][i], 0.5) * o3, x = [420, 960, 1500][i]; put(q.n, x, 840, { o }); put(q.a, x, 918, { o }); });
  put(T.q1, 960, 190, { o: dec(t, AT.yes - 0.1, 0.5) * out * (1 - acc(t, AT.soon - 0.2, 0.3)) }); put(T.q2, 960, 96, { o: dec(t, AT.soon + 0.3, 0.5) * out * (1 - acc(t, AT.cells - 0.3, 0.3)) });
  put(T.q3, 1270, 400, { o: dec(t, AT.cells, 0.6) * out, s: 1.15 });
  T.y.forEach((q, i) => { const x = i ? 1340 : 620, o = dec(t, AT.yes + 0.5, 0.5) * out * (1 - acc(t, AT.soon - 0.2, 0.3)); put(q.h, x, 330, { o }); put(q.n, x, 800, { o }); });
}

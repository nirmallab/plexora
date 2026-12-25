// ================================ what yes or no throws away ===================================
// Narration e01-e03 at 0.5, 11.8, 20.4
const TT = { a: 3.4, b: 6.5, both: 8.7, no: 12.4, gone: 17.0, all: 20.6, out: 26.3 };
const I = (id) => P.findIndex((p) => p.id === id), A1 = I("P07"), A2 = I("P31"), NO = I("P40");
function buildTime() {
  T.h = lbl("call", "How long each patient was followed"); T.h.style.fontSize = "46px";
  T.a = lbl("name", "Back in 26 days"); T.b = lbl("name", "Back in 4 years"); [T.a, T.b].forEach((e) => { e.style.color = BACK; });
  T.y = [lbl("tag out", "Yes"), lbl("tag out", "Yes")]; T.n = lbl("name", "Followed for 204 days"); T.n.style.color = CLEAR; T.q = lbl("name", "And then? Nobody knows."); T.q.style.color = GREY;
  T.w = lbl("num", "33"); T.ws = lbl("name", "still being<br>followed"); T.ws.style.color = GREY; T.ws.style.textAlign = "center";
}
function time(t) {
  const g = cx, out = 1 - acc(t, TT.out, 0.4); g.clearRect(0, 0, 1920, 1080);
  const f1 = mov(t, TT.a, 0.5) * (1 - mov(t, TT.no - 0.5, 0.5)), f2 = mov(t, TT.b, 0.5) * (1 - mov(t, TT.no - 0.5, 0.5)), f3 = mov(t, TT.no, 0.5) * (1 - mov(t, TT.all - 0.4, 0.5)), any = Math.max(f1, f3), sweep = mov(t, TT.all, 4.6), now = 2060 * sweep, run = t >= TT.all;
  put(T.h, 960, 96, { o: dec(t, 0.3, 0.6) * out * (1 - 0.0 * any) });
  P.forEach((p, i) => {
    const me = i === A1 ? f1 : i === A2 ? f2 : i === NO ? f3 : 0, a = dec(t, 0.2, 0.6) * out * L(1, L(0.16, 1, me), any);
    if (run) { drawLane(g, p, i, 1, a * 0.22); const e = Math.min(1, now / p.days); if (e > 0) drawLane(g, p, i, e, a, { ends: e >= 1 ? 1 : 0.35 }); }
    else drawLane(g, p, i, 1, a, { bold: me });
  });
  axis(g, dec(t, 0.2, 0.6) * out);
  if (run && sweep < 1) line(g, at(now), lane(0) - 14, at(now), lane(33) + 8, "#eef1f4", 2, 0.8 * out);
  put(T.a, at(26) + 34, lane(A1), { ax: 0, o: f1 * out }); put(T.b, at(1481) + 34, lane(A2), { ax: 0, o: f2 * out });
  const both = dec(t, TT.both, 0.5) * (1 - mov(t, TT.no - 0.5, 0.4)) * out; put(T.y[0], at(26) + 300, lane(A1), { ax: 0, o: both }); put(T.y[1], at(1481) + 290, lane(A2), { ax: 0, o: both });
  const un = dec(t, TT.gone, 0.6) * f3 * out; put(T.n, at(204) + 34, lane(NO), { ax: 0, o: f3 * out * (1 - un) });
  if (un > 0) { g.save(); g.setLineDash([3, 16]); line(g, at(204) + 26, lane(NO), at(1100), lane(NO), CLEAR, 4, un * 0.8); g.restore(); } put(T.q, at(1100) + 30, lane(NO), { ax: 0, o: un });
  const left = P.filter((p) => p.days >= now).length; T.w.textContent = String(run ? left : 33); const w = dec(t, TT.all, 0.4) * out; put(T.w, 165, 430, { o: w }); put(T.ws, 165, 530, { o: w });
}
// ================================ the T cells or the repair ===================================
// Narration g03 at 0.4
const PT = { five: 0.6, more: 2.5, better: 4.7, t: 6.0, r: 7.5, both: 9.2, out: 12.0 };
function buildPuzzle() {
  const card = (a, b) => { const e = add($(`<div class="paper" style="width:500px;text-align:center"><b style="font-size:38px;font-weight:300">${a}</b><i>${b}</i></div>`)); return e; };
  T.r = card("Can't repair DNA", "5 patients"); T.c = card("More CD8 T cells", "7% of their cells. Everyone else: 2%"); T.b = card("Never came back", "Back in 0 of 5. Everyone else: 23 of 28");
  T.q1 = lbl("num gold", "?"); T.q2 = lbl("num gold", "?");
}
function puzzle(t) {
  const g = cx, out = 1 - acc(t, PT.out, 0.4); g.clearRect(0, 0, 1920, 1080);
  const X = { r: [960, 290], c: [470, 760], b: [1450, 760] }, pull = (a, b, e) => [L(a[0], b[0], e), L(a[1], b[1], e)];
  const arrow = (a, b, e, col, w, o, dash) => { if (e <= 0 || o <= 0) return; const [x, y] = pull(a, b, e), k = Math.atan2(b[1] - a[1], b[0] - a[0]); g.save(); if (dash) g.setLineDash([4, 18]); line(g, a[0], a[1], x, y, col, w, o); g.restore(); if (e > 0.96) [-0.45, 0.45].forEach((d) => line(g, x, y, x - 26 * Math.cos(k + d), y - 26 * Math.sin(k + d), col, w, o)); };
  arrow([830, 390], [560, 645], mov(t, PT.more, 0.8), PLAIN, 4, out);
  const lit1 = mov(t, PT.t, 0.5), lit2 = mov(t, PT.r, 0.5), pulse = 0.75 + 0.25 * Math.cos((t - PT.both) * 3);
  arrow([762, 760], [1160, 760], mov(t, PT.t, 0.8), GOLD, 5, out * (t > PT.both ? pulse : 1), true); arrow([1090, 390], [1360, 645], mov(t, PT.r, 0.8), GOLD, 5, out * (t > PT.both ? pulse : 1), true);
  put(T.r, ...X.r, { o: dec(t, PT.five, 0.6) * out }); put(T.c, ...X.c, { o: dec(t, PT.more + 0.3, 0.6) * out }); put(T.b, ...X.b, { o: dec(t, PT.better, 0.6) * out });
  put(T.q1, 960, 690, { o: lit1 * out }); put(T.q2, 1320, 470, { o: lit2 * out });
}

const show_ = (t, out) => (a, b, d = 0.5) => dec(t, a, d) * (1 - acc(t, b, 0.35)) * out;
const pictures = async (names) => { T.im = {}; for (const n of names) { T.im[n] = new Image(); T.im[n].src = `${A}${n}.png`; await T.im[n].decode(); } };
const PM = "#7fb4d6", DM = "#a48bff", REDC = "#ff5a60";
const swatch = (c) => `<span style="display:inline-block;width:22px;height:22px;border-radius:11px;background:${c};margin-right:18px;vertical-align:-2px"></span>`;
// the study's patients in one line, the deficient ones last, the ones with two images at the end of their group
const ALL = [...D.patients].sort((a, b) => (a.dmmr - b.dmmr) || (a.cd8.length - b.cd8.length));
const GAP = 48, XS = (i) => 960 + (i - 16) * GAP;
// ================================ opening ===================================
// Narration a01-a04 at V (the take's own `voice`)
const V = [3.0, 11.3, 28.6, 39.8], END = 48.8, IT = { def: 0.4, fix: 2.6, more: 5.6, two: 2.6, ask: 6.3, cd8: 4.7, p1: 9.7, p2: 11.8, same: 15.6, ten: 0.9, pts: 3.2, img: 5.1, small: 7.0, five: 8.6 };
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Several images per patient")}</div></div>`));
  T.g = over(); T.ask = lbl("call gold", "Can you count them both?"); T.cd = lbl("name", swatch(REDC) + "CD8, on the T cells that can kill a tumor cell"); T.same = lbl("call", "The same tumor");
  T.pc = [["one", 10.98], ["two", 12.72]].map(([, v]) => lbl("call", `CD8 T cells, ${Math.round(v)}%`));
  T.n = [lbl("call", "33 patients"), lbl("call", "43 images"), lbl("call", "5 patients"), lbl("call", "10 images")]; T.d = [lbl("name", swatch(DM) + "MMR deficient: the tumor can't repair its DNA"), lbl("call gold", "Do they hold more T cells?")];
  return pictures(["one_nuclei", "one_cd8", "two_nuclei", "two_cd8"]);
}
function intro(t) {
  const g = T.g, out = 1 - acc(t, END, 0.5), go = acc(t, 2.6, 0.5), show = show_(t, out); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.5); put(T.ttl, 960, 510);
  const S = 760, Y = 90, off = 1 - acc(t, V[2] - 0.35, 0.4), red = L(0.55, 1, mov(t, V[1] + IT.cd8 - 0.2, 0.9)), blue = L(0.95, 0.6, mov(t, V[1] + IT.cd8 - 0.2, 0.9));
  [["one", 170, 2.9], ["two", 990, V[0] + IT.two - 0.5]].forEach(([n, x, at], i) => {
    put(T.pc[i], x + S / 2, 905, { o: show(V[1] + [IT.p1, IT.p2][i], V[2] - 0.35) });
    const a = dec(t, at, 0.9) * off, z = 1.02 + 0.03 * cl(t / 30), w = S * z; if (a <= 0) return;
    g.save(); g.beginPath(); g.roundRect(x, Y, S, S, 14); g.clip(); g.globalAlpha = a; g.fillStyle = "#000"; g.fillRect(x, Y, S, S); g.globalCompositeOperation = "lighter";
    g.globalAlpha = a * blue; g.drawImage(T.im[n + "_nuclei"], x - (w - S) / 2, Y - (w - S) / 2, w, w); g.globalAlpha = a * red; g.drawImage(T.im[n + "_cd8"], x - (w - S) / 2, Y - (w - S) / 2, w, w); g.restore();
    const lit = show(V[1] + [1.5, 3.4][i], V[1] + IT.cd8 + 0.2); if (lit > 0) { g.globalAlpha = lit * 0.9; g.strokeStyle = GOLD; g.lineWidth = 4; g.beginPath(); g.roundRect(x, Y, S, S, 14); g.stroke(); g.globalAlpha = 1; }
  });
  put(T.ask, 960, 940, { o: show(V[0] + IT.ask, V[1] - 0.3) }); put(T.cd, 960, 900, { o: show(V[1] + IT.cd8, V[1] + IT.p1 - 0.35) }); put(T.same, 960, 985, { o: show(V[1] + IT.same - 0.2, V[2] - 0.35) });
  // everyone: a dot is a patient, a square under it an image
  const v = V[2], a = dec(t, v - 0.1, 0.6) * out, fo = mov(t, v + IT.small, 0.7), im = mov(t, v + IT.img - 0.3, 0.8);
  // the deficient five come to the middle, larger
  if (a > 0) ALL.forEach((p, i) => {
    const m = p.dmmr ? fo : 0, o = a * dec(t, v - 0.1 + i * 0.02, 0.4) * (p.dmmr ? 1 : 1 - fo), two = p.cd8.length > 1, col = p.dmmr ? DM : PM, x = L(XS(i), 960 + (i - 30) * 150, m), y = L(450, 430, m), z = L(1, 2.1, m), k = mov(t, v + IT.ten, 0.8);
    circle(g, x, y, 15 * z, { fill: col, a: o }); if (two && k > 0) circle(g, x, y, (15 + 7 * k) * z, { stroke: GOLD, w: 2.5, a: o * k * (1 - m) });
    p.cd8.forEach((_, q) => { const e = o * Math.max(im, two ? k : 0), w = 26 * z; if (e > 0) { g.globalAlpha = e; g.fillStyle = col; g.beginPath(); g.roundRect(x - w / 2, L(530, 540, m) + q * 36 * z, w, w, 4 * z); g.fill(); g.globalAlpha = 1; } });
  });
  put(T.n[0], 960, 340, { o: show(v + IT.pts, v + IT.small) }); put(T.n[1], 960, 700, { o: show(v + IT.img, v + IT.small) });
  put(T.n[2], 960, 310, { o: show(v + IT.small + 0.3, END) }); put(T.n[3], 960, 790, { o: show(v + IT.five + 0.9, V[3] - 0.1) });
  put(T.d[0], 960, 790, { o: show(V[3] + IT.def, V[3] + IT.more - 0.25) }); put(T.d[1], 960, 790, { o: show(V[3] + IT.more, END) });
}
// ================================ the labels dealt out at random ===================================
// Narration d01 at 0.5, d02 at S2. False alarms at 0.05 for CD8 T cells in 4,000 shuffles (check/model.py): 5.0% by patient, 11.2% by image
const ST = { deal: 4.8, none: 6.8, many: 8.7, fair: 11.0, pat: 15.4, img: 18.1, nine: 19.1 }, S2 = 21.0, SE = 28.6, HIT = { patients: 5.0, images: 11.2 };
const five = (k) => { let s = (k * 2654435761 + 12345) >>> 0; const r = () => { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; return s / 4294967296; }; const q = new Set(); while (q.size < 5) q.add(Math.floor(r() * 33)); return q; };
function buildShuffle() {
  T.g = over(); T.h = lbl("call", "Deal out the labels at random"); T.none = lbl("call gold", "Now there's nothing to find"); T.k = [lbl("name", swatch(DM) + "Deficient"), lbl("name", swatch(PM) + "Everyone else")];
  T.c = lbl("num", "0"); T.cs = lbl("name", "shuffles"); T.f = lbl("name", "A fair test: 1 in 20"); T.ft = lbl("head", "False alarms, CD8 T cells");
  T.b = [["Count patients", HIT.patients, "1 in 20"], ["Count images", HIT.images, "1 in 9"]].map(([n, p, s]) => ({ n: lbl("call", n), p, s: lbl("call", s) }));
  T.a = [lbl("call", "Two images of one patient look alike"), lbl("name", "Each dot is one of the ten patients with two images"), lbl("name", "CD8 T cells, first image"), lbl("name", "Second image"), lbl("name", "The same in both"), lbl("call gold", "The second tells you little new")];
}
function shuffle(t) {
  const g = T.g, out = 1 - acc(t, SE, 0.4), show = show_(t, out), one = 1 - acc(t, S2 - 0.3, 0.35); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  const many = cl((t - ST.many) / 6), n = t < ST.deal ? 0 : t < ST.many ? 1 + Math.floor((t - ST.deal) / 0.8) : Math.round(L(5, 4000, MOV(many))), step = t < ST.deal ? -1 : t < ST.many ? Math.floor((t - ST.deal) / 0.8) : 5 + Math.floor((Math.min(t, ST.many + 6) - ST.many) * 10);
  const pick = step < 0 ? null : five(step), top = L(470, 270, mov(t, ST.fair - 0.4, 0.9)), a = dec(t, 1.4, 0.6) * one * out;
  ALL.forEach((p, i) => { const d = pick ? pick.has(i) : p.dmmr, col = d ? DM : PM; circle(g, XS(i), top, d ? 17 : 14, { fill: col, a }); });
  put(T.h, 960, top - 130, { o: show(ST.deal - 0.4, ST.none) }); put(T.none, 960, top - 130, { o: show(ST.none + 0.1, ST.many + 0.1) });
  T.k.forEach((q, i) => put(q, 780 + i * 330, top + 90, { o: show(1.8, ST.fair - 0.4) }));
  T.c.textContent = n.toLocaleString("en-US"); put(T.c, 960, top - 140, { ax: 1, o: show(ST.many + 0.3, S2 - 0.3) }); put(T.cs, 985, top - 126, { ax: 0, o: show(ST.many + 0.3, S2 - 0.3) });
  const X0 = 720, PX = 62, o = show(ST.fair, S2 - 0.3), xf = X0 + 5 * PX; put(T.ft, X0, 430, { ax: 0, o });
  T.b.forEach((b, i) => { const y = 510 + i * 170, at = [ST.pat, ST.img][i], k = mov(t, at, 1.0), oo = show(at - 0.2, S2 - 0.3); put(b.n, X0 - 40, y + 45, { ax: 1, o: oo });
    g.globalAlpha = oo; g.fillStyle = i ? REDC : "#7fe0a6"; g.beginPath(); g.roundRect(X0, y, Math.max(1, b.p * PX * k), 90, 6); g.fill(); g.globalAlpha = 1; put(b.s, X0 + b.p * PX * k + 30, y + 45, { ax: 0, o: show(at + 0.7, S2 - 0.3) }); });
  if (o > 0) { g.setLineDash([10, 10]); line(g, xf, 480, xf, 480 + 330 * mov(t, ST.fair, 0.8), GOLD, 3, o); g.setLineDash([]); } put(T.f, xf, 850, { o });
  // the ten patients' two images, one against the other
  const P0 = { x: 330, y: 850, s: 640, m: 14 }, q = show(S2 + 0.1, SE), X = (v) => P0.x + v / P0.m * P0.s, Y = (v) => P0.y - v / P0.m * P0.s;
  if (q > 0) { line(g, X(0), Y(0), X(14), Y(0), "#5a636d", 2, q); line(g, X(0), Y(0), X(0), Y(14), "#5a636d", 2, q); g.setLineDash([8, 10]); line(g, X(0), Y(0), X(14), Y(14), "#8a939d", 2, q); g.setLineDash([]);
    ALL.filter((p) => p.cd8.length > 1).forEach((p, i) => circle(g, X(p.cd8[0]), Y(p.cd8[1]), 13 * dec(t, S2 + 0.2 + i * 0.08, 0.5), { fill: p.dmmr ? DM : PM, a: q })); }
  put(T.a[0], 1060, 400, { ax: 0, o: show(S2 + 0.6, SE) }); T.a[0].style.fontSize = "48px"; put(T.a[1], 1060, 470, { ax: 0, o: show(S2 + 0.6, SE) }); put(T.a[5], 1060, 620, { ax: 0, o: show(S2 + 3.3, SE) }); T.a[5].style.fontSize = "48px";
  put(T.a[2], X(7), P0.y + 45, { o: q }); put(T.a[3], P0.x - 24, Y(14) - 34, { ax: 0, o: q }); T.a[4].style.color = "#9aa4ae"; put(T.a[4], X(14) - 10, Y(14) - 34, { ax: 1, o: q });
}
// ================================ what an average hides ===================================
// Narration e01 at 0.5
const BT = { two: 3.1, agree: 4.7, dont: 6.4, twice: 7.8, avg: 10.3, keep: 12.0, all: 14.2, between: 17.1, within: 19.4 }, BE = 22.4;
const TWO = D.patients.filter((p) => p.cd8.length > 1).map((p) => ({ ...p, m: (p.cd8[0] + p.cd8[1]) / 2 })).sort((a, b) => a.m - b.m);
function buildBase() {
  T.g = over(); T.t = [lbl("call", "These two agree"), lbl("call", "These don't"), lbl("call gold", "The average hides that"), lbl("call", "A mixed model keeps every image"), lbl("call", "How much patients differ"), lbl("call", "How much two images of one patient differ")];
  T.v = [lbl("name", "10.6%"), lbl("name", "4.9%"), lbl("name", "11.0%"), lbl("name", "7.7%")]; T.ax = lbl("name", "CD8 T cells, % of an image"); T.tk = [0, 5, 10].map((v) => lbl("sub", v + "%"));
}
function base(t) {
  const g = T.g, out = 1 - acc(t, BE, 0.4), show = show_(t, out), Y = (v) => 880 - v * 47, X = (i) => 480 + i * 118; cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  const o = dec(t, 1.0, 0.6) * out; [0, 5, 10].forEach((v, i) => { line(g, 420, Y(v), 1620, Y(v), "#2b3138", 2, o); put(T.tk[i], 400, Y(v), { ax: 1, o }); }); put(T.ax, 420, Y(13.6), { ax: 0, o });
  const av = mov(t, BT.avg - 0.2, 0.8) * (1 - mov(t, BT.keep, 0.8)), all = mov(t, BT.all - 0.3, 0.9), wi = mov(t, BT.within, 0.6), be = mov(t, BT.between, 0.7) * (1 - 0.7 * wi);
  TWO.forEach((p, i) => {
    const mine = p.id === "P23" || p.id === "P35", a = (mine ? dec(t, BT.two - 0.3, 0.6) : all) * out, other = p.id === "P23" ? mov(t, BT.dont, 0.5) * (1 - mov(t, BT.avg - 0.3, 0.5)) : 0, col = p.dmmr ? DM : PM; if (a <= 0) return;
    const dim = a * (1 - 0.55 * other), k = Math.max(mine ? mov(t, p.id === "P35" ? BT.dont : BT.agree, 0.6) : 0, all);
    line(g, X(i), Y(L(p.cd8[0], p.m, av)), X(i), Y(L(p.cd8[1], p.m, av)), wi > 0 ? mix(col, GOLD, wi) : col, 6 + 3 * wi, dim * 0.75 * k);
    p.cd8.forEach((v) => circle(g, X(i), Y(L(v, p.m, av)), 15 + 5 * av, { fill: col, a: dim * (1 - 0.5 * be) }));
    if (be > 0) line(g, X(i) - 34, Y(p.m), X(i) + 34, Y(p.m), "#ffffff", 5, be * a);
  });
  const i35 = TWO.findIndex((p) => p.id === "P35"), i23 = TWO.findIndex((p) => p.id === "P23"), hi = Math.max(...TWO[i35].cd8), lo = Math.min(...TWO[i35].cd8);
  put(T.v[0], X(i35) - 34, Y(hi), { ax: 1, o: show(BT.twice, BT.avg - 0.2) }); put(T.v[1], X(i35) - 34, Y(lo), { ax: 1, o: show(BT.twice, BT.avg - 0.2) });
  put(T.v[3], X(i35) - 38, Y(TWO[i35].m), { ax: 1, o: show(BT.avg + 0.5, BT.keep) }); put(T.v[2], X(i23) + 38, Y(TWO[i23].m), { ax: 0, o: show(BT.avg + 0.5, BT.keep) });
  put(T.t[0], 960, 120, { o: show(BT.agree, BT.dont - 0.2) }); put(T.t[1], 960, 120, { o: show(BT.dont, BT.avg - 0.3) }); put(T.t[2], 960, 120, { o: show(BT.avg, BT.keep - 0.3) });
  put(T.t[3], 960, 120, { o: show(BT.keep, BT.between - 0.2) }); put(T.t[4], 960, 120, { o: show(BT.between, BT.within - 0.2) }); T.t[5].style.color = GOLD; put(T.t[5], 960, 120, { o: show(BT.within, BE) });
}
// ================================ which one ===================================
// Narration g01 at 0.5
const WT = { ask: 0.7, one: 2.3, same: 3.5, cmp: 5.5, more: 9.5, mix: 11.6, three: 12.6, choose: 14.9 }, WE = 20.8;
function buildWhich() {
  T.q = lbl("head", "Which one do you use?");
  T.c = [["Compare groups", ["One image each", "Or the same number each"], "Count each patient"], ["Mixed model", ["Some patients have more than others"], "Keeps every image"]].map(([n, l, s]) => ({ box: lbl("setc", ""), n: lbl("call", n), l: l.map((x) => lbl("name", x)), s: lbl("name gold", s) }));
  T.c.forEach((c) => { c.box.style.width = "760px"; c.box.style.height = "400px"; }); T.w = [lbl("call", "At least 3 patients in each group"), lbl("call gold", "Choose before you look")];
}
function which(t) {
  cx.clearRect(0, 0, 1920, 1080); const E = WE, out = 1 - acc(t, E, 0.4), show = show_(t, out); put(T.q, 960, 150, { o: show(WT.ask, E) });
  T.c.forEach((c, i) => { const x = 560 + i * 800, at = i ? WT.more : WT.one, name = i ? WT.mix : WT.cmp; put(c.box, x, 450, { o: show(at - 0.3, E) }); put(c.n, x, 330, { o: show(name, E) });
    c.l.forEach((q, j) => put(q, x, 440 + j * 58, { o: show(i ? WT.more : [WT.one, WT.same][j], E) })); put(c.s, x, 580, { o: show(name + 0.6, E) }); });
  put(T.w[0], 960, 770, { o: show(WT.three, E) }); put(T.w[1], 960, 870, { o: show(WT.choose, E) });
}

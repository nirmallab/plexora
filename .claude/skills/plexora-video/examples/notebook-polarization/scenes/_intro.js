// ================================ opening ===================================
// Narration a01-a08 at V (the take's own `voice`). The cell stands on the left while it is measured; what is said of it is on the right.
const V = [3.1, 12.4, 22.4, 32.6, 42.8, 53.0, 67.0, 81.0], END = 88.6;
const BOX = { x: 110, y: 90, s: 900 }, RX = 1110, Z0 = BOX.s / D.side, F = D.focal, GREEN = "#2ee86b", SIGNAL = "#ff4b4b";
const pct = (v) => `${Math.round(v * 100)} in 100`;
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Cell polarization")}</div></div>`));
  T.pic = add($(`<div class="pic" style="width:${BOX.s}px;height:${BOX.s}px;border-radius:14px">${["nuc", "pd1", "pdl1"].map((k) => `<img src="${A}cell_${k}.png" style="mix-blend-mode:screen">`).join("")}</div>`));
  T.g = over();
  T.t = lbl("call", "A CD8 T cell"); T.ts = lbl("sub", "One of 9,335 in this study");
  T.red = lbl("call", `<span style="color:${SIGNAL}">PD-1</span>`); T.reds = lbl("name", "The brake on a T cell"); T.side = lbl("name gold", "Gathered on one side");
  T.gre = lbl("call", `<span style="color:${GREEN}">PD-L1</span>`); T.gres = lbl("name", "Presses that brake"); T.both = lbl("name", `<span style="color:#ffd86b">Yellow</span>: both, where they touch`);
  T.mid = lbl("name", `<span style="display:inline-block;width:20px;height:20px;border-radius:10px;background:#fff;margin-right:18px;vertical-align:-1px"></span>Middle of the cell`);
  T.sig = lbl("name", `<span style="display:inline-block;width:20px;height:20px;border-radius:10px;background:${GOLD};margin-right:18px;vertical-align:-1px"></span>Where the red is gathered`);
  T.arr = lbl("call", "Which way, and how strongly"); T.arr.style.fontSize = "46px";
  T.way = ["Toward", "Away", "Sideways"].map((w, i) => ({ n: lbl("num", ["+", "−", "0"][i]), w: lbl("name", w) }));
  T.way.forEach((q, i) => { q.n.style.color = [RED, BLUE, "#eef1f4"][i]; q.n.style.fontSize = "76px"; });
  T.many = lbl("name", `${D.arrows.length.toLocaleString("en-US")} cells, from ${D.images} images`); T.pl = lbl("name", `<span style="color:${GREEN}">PD-L1 is always here</span>`);
  T.to = { n: lbl("num", pct(D.toward)), s: lbl("name", "point toward") }; T.aw = { n: lbl("num", pct(D.away)), s: lbl("name", "point away") }; T.to.n.style.color = RED; T.aw.n.style.color = BLUE;
  [T.to.n, T.aw.n].forEach((e) => { e.style.fontSize = "64px"; }); T.luck = lbl("sub", "By luck it would be 25 and 25"); T.mean = lbl("name gold", "The average, drawn 10 times longer");
  T.spill = lbl("head", "Light spills over a border"); T.lean = lbl("head", "A whole patch leans one way"); T.lean2 = lbl("name gold", "Take out what the area shares");
  T.a1 = lbl("call", "Where a protein sits."); T.a2 = lbl("call", "Not what it does."); T.a2.style.color = GREY;
}
const arrow = (g, x1, y1, x2, y2, col, w, a = 1, h = 14) => { if (a <= 0) return; const d = Math.hypot(x2 - x1, y2 - y1); if (d < 1) return; const ux = (x2 - x1) / d, uy = (y2 - y1) / d, k = Math.min(h, d * 0.6); line(g, x1, y1, x2 - ux * k * 0.7, y2 - uy * k * 0.7, col, w, a);
  g.globalAlpha = a; g.fillStyle = col; g.beginPath(); g.moveTo(x2, y2); g.lineTo(x2 - ux * k - uy * k * 0.55, y2 - uy * k + ux * k * 0.55); g.lineTo(x2 - ux * k + uy * k * 0.55, y2 - uy * k - ux * k * 0.55); g.closePath(); g.fill(); g.globalAlpha = 1; };
// the colour of a direction: red toward, blue away, pale sideways
const toward = (c) => (c >= 0 ? mix("#d9dde2", "#ff5a47", Math.min(1, c * 1.15)) : mix("#d9dde2", "#4a97ff", Math.min(1, -c * 1.15)));
const rnd = (i) => { const v = Math.sin(i * 127.1 + 11.7) * 43758.5453; return v - Math.floor(v); };
function intro(t) {
  const g = T.g, out = 1 - acc(t, END, 0.5), go = acc(t, 2.7, 0.5); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.6); put(T.ttl, 960, 510);
  const show = (a, b, d = 0.5) => dec(t, a, d) * (1 - acc(t, b, 0.35)) * out;
  // the picture, closing in on the cell
  const seen = dec(t, 3.0, 1.2) * (1 - mov(t, V[5] - 0.5, 0.6)) * out, z = L(1, 1.28, mov(t, 6.4, 4.0)), cxp = L(D.side / 2, F.x + 6, mov(t, 6.4, 4.0)) * Z0, cyp = L(D.side / 2, F.y - 4, mov(t, 6.4, 4.0)) * Z0;
  const ox = Math.min(0, Math.max(BOX.s - BOX.s * z, BOX.s / 2 - cxp * z)), oy = Math.min(0, Math.max(BOX.s - BOX.s * z, BOX.s / 2 - cyp * z)), X = (x) => BOX.x + ox + x * Z0 * z, Y = (y) => BOX.y + oy + y * Z0 * z;
  put(T.pic, BOX.x, BOX.y, { ax: 0, ay: 0, o: seen });
  T.pic.querySelectorAll("img").forEach((i, k) => { i.style.transformOrigin = "0 0"; i.style.transform = `translate(${ox}px, ${oy}px) scale(${z})`; i.style.opacity = String([1, mov(t, V[1] + 1.6, 0.9), mov(t, V[2] + 1.8, 0.9)][k]); });
  g.save(); g.beginPath(); g.roundRect(BOX.x, BOX.y, BOX.s, BOX.s, 14); g.clip();
  D.cells.forEach((c) => {
    const me = c.id === F.id, a = seen * (me ? mov(t, V[1] - 1.0, 0.6) : c.carrier ? mov(t, V[2] + 1.0, 0.6) * 0.75 : 0); if (a <= 0) return;
    g.beginPath(); for (let i = 0; i < c.ring.length; i += 2) (i ? g.lineTo(X(c.ring[i] + 0.5), Y(c.ring[i + 1] + 0.5)) : g.moveTo(X(c.ring[0] + 0.5), Y(c.ring[1] + 0.5))); g.closePath(); g.globalAlpha = a; g.strokeStyle = me ? "#ffffff" : GREEN; g.lineWidth = me ? 3.5 : 2.5; g.stroke(); g.globalAlpha = 1;
  });
  // it could be spread all the way round
  const rounded = show(V[1] + 4.9, V[1] + 7.0) * seen, me = D.cells.find((c) => c.id === F.id);
  if (rounded > 0) { g.beginPath(); for (let i = 0; i < me.ring.length; i += 2) (i ? g.lineTo(X(me.ring[i] + 0.5), Y(me.ring[i + 1] + 0.5)) : g.moveTo(X(me.ring[0] + 0.5), Y(me.ring[1] + 0.5))); g.closePath(); g.globalAlpha = rounded * 0.75; g.setLineDash([14, 14]); g.strokeStyle = SIGNAL; g.lineWidth = 12; g.stroke(); g.setLineDash([]); g.globalAlpha = 1; }
  // the middle, where the red is gathered, and the arrow between them
  const qx = F.x + F.u * 12.5, qy = F.y + F.v * 12.5, m = seen * mov(t, V[3] + 1.0, 0.4), q = seen * mov(t, V[3] + 3.4, 0.5), e = mov(t, V[3] + 5.0, 0.8);
  const nb = D.cells.find((c) => c.carrier), n = seen * mov(t, V[4] + 0.8, 0.8) * (1 - 0);
  if (n > 0) { const k = mov(t, V[4] + 0.8, 1.0); g.setLineDash([10, 12]); line(g, X(F.x), Y(F.y), L(X(F.x), X(F.x + F.tx * 46), k), L(Y(F.y), Y(F.y + F.ty * 46), k), GREEN, 4, n); g.setLineDash([]); }
  if (q > 0) arrow(g, X(F.x), Y(F.y), L(X(F.x), X(qx), e), L(Y(F.y), Y(qy), e), GOLD, 8, q, 30);
  circle(g, X(F.x), Y(F.y), 10, { fill: "#ffffff", a: m }); if (e < 0.98) circle(g, X(qx), Y(qy), 11, { fill: GOLD, a: q });
  g.restore();
  put(T.t, RX, 300, { ax: 0, o: show(V[1] - 0.6, V[3] - 0.3) }); put(T.ts, RX, 360, { ax: 0, o: show(V[1] - 0.4, V[3] - 0.3) });
  put(T.red, RX, 480, { ax: 0, o: show(V[1] + 1.7, V[3] - 0.3) }); put(T.reds, RX, 545, { ax: 0, o: show(V[1] + 2.4, V[3] - 0.3) }); put(T.side, RX, 595, { ax: 0, o: show(V[1] + 7.4, V[3] - 0.3) });
  put(T.gre, RX, 710, { ax: 0, o: show(V[2] + 1.9, V[3] - 0.3) }); put(T.gres, RX, 775, { ax: 0, o: show(V[2] + 3.2, V[3] - 0.3) }); put(T.both, RX, 825, { ax: 0, o: show(V[2] + 6.0, V[3] - 0.3) });
  put(T.mid, RX, 420, { ax: 0, o: show(V[3] + 1.0, V[4] - 0.3) }); put(T.sig, RX, 500, { ax: 0, o: show(V[3] + 3.4, V[4] - 0.3) }); put(T.arr, RX, 610, { ax: 0, o: show(V[3] + 5.2, V[4] - 0.3) });
  // toward, away, sideways
  [[1, 0], [-1, 0], [0, -1]].forEach(([dx, dy], i) => {
    const o = show(V[4] + [2.9, 4.8, 6.7][i], V[5] - 0.4), y = 270 + i * 250, x = RX + 90; circle(g, x, y, 62, { stroke: "#ffffff", w: 3, a: o }); circle(g, x + 142, y, 62, { stroke: GREEN, w: 3, a: o }); circle(g, x + 142, y, 62, { fill: GREEN, a: o * 0.16 });
    arrow(g, x, y, x + dx * 54, y + dy * 54, GOLD, 7, o, 26); put(T.way[i].n, RX + 390, y, { ax: 0.5, o }); put(T.way[i].w, RX + 450, y, { ax: 0, o });
  });
  // two thousand of them, turned so that PD-L1 is on the right
  const many = show(V[5] + 0.2, V[6] - 0.4, 0.6);
  if (many > 0) {
    const CX = 800, CY = 520, R = 330, k = cl((t - V[5] - 1.6) / 4.2), dim = L(1, 0.32, mov(t, V[5] + 8.2, 0.8)), N = Math.floor(D.arrows.length * k);
    circle(g, CX, CY, R + 26, { stroke: "#4d535c", w: 1.5, a: many }); circle(g, CX + R + 118, CY, 62, { stroke: GREEN, w: 3, a: many }); circle(g, CX + R + 118, CY, 62, { fill: GREEN, a: many * 0.16 });
    for (let i = 0; i < N; i++) { const [a, s] = D.arrows[(i * 997) % D.arrows.length], r = Math.min(1, s / 0.9) * R; line(g, CX, CY, CX + Math.cos(a) * r, CY + Math.sin(a) * r, toward(Math.cos(a)), 1.4, many * dim * 0.5); }
    const b = mov(t, V[5] + 9.0, 1.0); arrow(g, CX, CY, CX + D.mean * 10 / 0.9 * R * b, CY, GOLD, 11, many * b, 36);
    put(T.many, CX, 960, { o: many * mov(t, V[5] + 1.4, 0.5) }); put(T.pl, CX + R + 56, CY + 100, { ax: 0, o: many * mov(t, V[5] + 1.0, 0.5) }); put(T.mean, CX, 105, { o: many * b });
  } else [T.many, T.pl, T.mean].forEach((x) => put(x, 0, 0, { o: 0 }));
  const o6 = show(V[5] + 9.4, V[6] - 0.4); put(T.to.n, 1500, 350, { ax: 0, o: o6 }); put(T.to.s, 1500, 410, { ax: 0, o: o6 }); put(T.aw.n, 1500, 530, { ax: 0, o: o6 }); put(T.aw.s, 1500, 590, { ax: 0, o: o6 }); put(T.luck, 1500, 680, { ax: 0, o: show(V[5] + 10.4, V[6] - 0.4) });
  // two things that fake it: light over a border, and a patch that leans
  const s1 = show(V[6] + 1.6, V[7] - 0.4), s2 = show(V[6] + 4.9, V[7] - 0.4), gx = 500, gy = 560;
  if (s1 > 0) { const k = mov(t, V[6] + 2.4, 1.4), h = g.createRadialGradient(gx + 118, gy, 20, gx + 118, gy, 120 + 130 * k); h.addColorStop(0, "rgba(255,75,75,0.95)"); h.addColorStop(0.45, "rgba(255,75,75,0.55)"); h.addColorStop(1, "rgba(255,75,75,0)"); g.globalAlpha = s1; g.fillStyle = h; g.beginPath(); g.arc(gx + 118, gy, 260, 0, 7); g.fill(); g.globalAlpha = 1;
    circle(g, gx - 118, gy, 116, { stroke: "#ffffff", w: 3, a: s1 }); circle(g, gx + 118, gy, 116, { stroke: "#ffffff", w: 3, a: s1 }); }
  put(T.spill, gx, 300, { o: s1 }); put(T.lean, 1370, 300, { o: s2 });
  if (s2 > 0) { const fix = mov(t, V[6] + 9.6, 1.2); for (let i = 0; i < 20; i++) { const x = 1130 + (i % 5) * 120, y = 420 + Math.floor(i / 5) * 105, a = rnd(i) * 6.283, r = 10 + rnd(i + 50) * 22, sx = L(40, 0, fix), sy = L(-22, 0, fix); circle(g, x, y, 42, { stroke: "#ffffff", w: 2, a: s2 * 0.55 }); arrow(g, x, y, x + sx + Math.cos(a) * r * L(0.45, 1, fix), y + sy + Math.sin(a) * r * L(0.45, 1, fix), mix("#ffb35a", "#eef1f4", fix), 5, s2, 18); } }
  put(T.lean2, 1370, 870, { o: show(V[6] + 9.4, V[7] - 0.4) });
  put(T.a1, 960, 480, { o: show(V[7] + 1.6, END) }); put(T.a2, 960, 590, { o: show(V[7] + 4.2, END) });
}

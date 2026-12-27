// ================================ opening ===================================
// Narration a01-a03 at V (the take's own `voice`). CRC_27: its cells, then its tissue, then a line round one lumen.
// a01 "one piece of colon cancer .. each dot is a cell (2.0). More than half .. immune (3.9). That's the gray (7.0). No other (8.2)"
// a02 "the tissue. The red rings (2.0) .. the green cells, packed inside (3.9) .. the hollow middle (6.4) .. the lumen (8.3)"
// a03 "If you count the whole image (0.0) .. So how do you tell (3.0) .. You draw around it (5.5)"
const V = window.VOICE_INTRO || [2.6, 13.9, 24.6], END = V[2] + 7.6;
const PX = 110, PY = 90, PS = 900, K = PS / D.size, TX = 1090;           // the picture, and where the words start
const BOX = D.ring.reduce((b, [x, y]) => [Math.min(b[0], x), Math.min(b[1], y), Math.max(b[2], x), Math.max(b[3], y)], [1e9, 1e9, 0, 0]);
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Which part do you mean?")}</div></div>`));
  T.img = new Image(); T.img.src = A + "tissue.jpg"; T.g = over();
  T.pct = [lbl("num", Math.floor(D.shares[0] * 100) + "%"), lbl("name", "of these cells are only “Immune”"), lbl("sub", "Each bar is one of the 43 images")];
  T.see = [lbl("call", '<span style="color:#ff8f80">Red</span> rings: glands'), lbl("call", '<span style="color:#7fe0a6">Green</span>: immune cells'), lbl("call gold", "The lumen")];
  T.ask = [lbl("num", D.cells.toLocaleString("en-US")), lbl("name", "cells in this image, all of them counted"), lbl("call", "Which place do you mean?"), lbl("call gold", "Draw around it")];
  T.ord = D.x.map((_, i) => ((i * 7919) % D.x.length) / D.x.length);
  return T.img.decode();
}
function intro(t) {
  const g = T.g, out = 1 - acc(t, END, 0.4), go = acc(t, V[0] - 0.4, 0.5); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  const show = (a, b, d = 0.5) => dec(t, a, d) * (1 - acc(t, b, 0.35)) * out;
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, V[0] - 0.5); put(T.ttl, 960, 510);
  // the picture: a window on the image, moving in on the big lumen while a02 speaks of it
  const z = mov(t, V[1] + 3.6, 2.4), s = K * L(1, 1.72, z), mid = [(BOX[0] + BOX[2]) / 2, (BOX[1] + BOX[3]) / 2];
  const fx = L(D.size / 2, Math.min(mid[0], D.size - PS / s / 2), z), fy = L(D.size / 2, Math.max(mid[1], PS / s / 2), z);
  const X = (x) => PX + PS / 2 + (x - fx) * s, Y = (y) => PY + PS / 2 + (y - fy) * s;
  const on = dec(t, V[0] - 0.2, 0.6) * out, tis = mov(t, V[1] - 0.3, 1.0);
  if (on > 0) {
    g.save(); g.globalAlpha = on; g.beginPath(); g.roundRect(PX, PY, PS, PS, 12); g.fillStyle = "#0d1014"; g.fill(); g.clip();
    if (tis > 0) { g.globalAlpha = on * tis; g.drawImage(T.img, X(0), Y(0), D.size * s, D.size * s); }
    const only = mov(t, V[0] + 3.9, 0.7), drawn = mov(t, V[2] + 5.3, 1.3), back = dec(t, V[2], 0.6), caught = mov(t, V[2] + 6.3, 0.5);
    const dots = (1 - tis) + back * 0.75;
    if (dots > 0.01) for (let i = 0; i < D.x.length; i++) {
      const pop = dec(t, V[0] + T.ord[i] * 1.3, 0.4); if (pop <= 0) continue;
      const gray = D.t[i] === D.gray, a = (tis < 1 ? (gray ? 1 : 1 - 0.8 * only) * (1 - tis) : back * L(0.62, D.in[i] ? 1 : 0.16, caught));
      if (a <= 0.01) continue;
      g.globalAlpha = on * pop * a; g.fillStyle = tis < 1 ? D.types[D.t[i]] : D.in[i] ? mix("#d8dee6", GOLD, caught) : "#d8dee6";
      g.beginPath(); g.arc(X(D.x[i]), Y(D.y[i]), 2.7 * (0.4 + 0.6 * pop) * (tis < 1 ? 1 : 1.15), 0, 7); g.fill();
    }
    if (drawn > 0) {
      const R = [...D.ring, D.ring[0]], n = drawn * (R.length - 1), m = Math.floor(n); g.globalAlpha = on; g.strokeStyle = GOLD; g.lineWidth = 4; g.lineJoin = g.lineCap = "round"; g.beginPath();
      R.slice(0, m + 1).forEach(([x, y], i) => (i ? g.lineTo : g.moveTo).call(g, X(x), Y(y)));
      let tip = R[m]; if (m < R.length - 1) { tip = [L(R[m][0], R[m + 1][0], n - m), L(R[m][1], R[m + 1][1], n - m)]; g.lineTo(X(tip[0]), Y(tip[1])); }
      g.stroke(); if (drawn < 1) { g.fillStyle = "#fff"; g.beginPath(); g.arc(X(tip[0]), Y(tip[1]), 8, 0, 7); g.fill(); }
    }
    g.restore();
    line(g, PX, PY, PX, PY, "#000", 0, 0);
  }
  // a01: the share, then every image's
  const e1 = V[1] - 0.6;
  put(T.pct[0], TX, 330, { ax: 0, o: show(V[0] + 4.0, e1) }); put(T.pct[1], TX, 412, { ax: 0, o: show(V[0] + 4.3, e1) }); put(T.pct[2], TX, 800, { ax: 0, o: show(V[0] + 8.0, e1) });
  D.shares.forEach((v, i) => { const h = 250 * (v / D.shares[0]) * dec(t, V[0] + 7.8 + i * 0.02, 0.6), a = show(V[0] + 7.8, e1); if (a <= 0) return; g.globalAlpha = a; g.fillStyle = i ? "#5a6470" : GOLD; g.beginPath(); g.roundRect(TX + i * 16.6, 760 - h, 11, h, 2); g.fill(); g.globalAlpha = 1; });
  // a02
  const e2 = V[2] - 0.5; [[2.0, 380], [4.2, 480], [8.2, 640]].forEach(([d, y], i) => put(T.see[i], TX, y, { ax: 0, o: show(V[1] + d, e2) }));
  // a03
  put(T.ask[0], TX, 360, { ax: 0, o: show(V[2] + 0.2, END) }); put(T.ask[1], TX, 442, { ax: 0, o: show(V[2] + 0.5, END) });
  put(T.ask[2], TX, 610, { ax: 0, o: show(V[2] + 3.2, END) }); put(T.ask[3], TX, 700, { ax: 0, o: show(V[2] + 5.4, END) });
}

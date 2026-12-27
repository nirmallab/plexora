// ================================ opening ===================================
// Narration a01-a03 at V (the take's own `voice`). Two tumors side by side; then what is counted of them.
const V = [3.0, 18.0, 28.9], END = V[2] + 15.0;
const S = 720, PX = [200, 1000], PY = 100, TUMOR = "#5b8fd6";
const swatch = (c) => `<span style="display:inline-block;width:20px;height:20px;border-radius:10px;background:${c};margin-right:14px;vertical-align:-1px"></span>`;
const AT = { "Epithelial": 6.0, "Macrophage": 8.0, "CD8 T cell": 10.0, "CD4 T cell": 10.8, "T cell": 10.8, "Treg": 10.8 };   // when a01 names each color
const picture = async () => { T.img = await Promise.all(D.pairs.map(async (p) => { const i = new Image(); i.src = A + p.name + ".png"; await i.decode(); return i; })); };
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("What each tumor is made of")}</div></div>`));
  T.g = over();
  T.key = [["Tumor", "Epithelial"], ["Macrophages", "Macrophage"], ["CD8 T cells", "CD8 T cell"], ["CD4 T cells", "CD4 T cell"], ["Tregs", "Treg"]].map(([a, k]) => ({ e: lbl("name", swatch(D.colors[k]) + a), k }));
  T.sh = D.pairs.map((p) => lbl("num", `${Math.round(p.share)}%`)); T.sw = D.pairs.map(() => lbl("name", "of the cells are tumor"));
  T.ct = D.pairs.map((p) => lbl("num gold", p.tumor.toLocaleString("en-US"))); T.cw = D.pairs.map(() => lbl("name", "tumor cells"));
  T.m = [["How much of the mix", "Share"], ["How many in each mm²", "Density"], ["How brightly they stain", "Intensity"]].map(([a, b]) => ({ a: lbl("call", a), b: lbl("name gold", b) }));
  return picture();
}
function intro(t) {
  const g = T.g, out = 1 - acc(t, END, 0.5), go = acc(t, 2.6, 0.5); cx.clearRect(0, 0, 1920, 1080); g.clearRect(0, 0, 1920, 1080);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.5); put(T.ttl, 960, 510);
  const seen = dec(t, 3.1, 1.2) * (1 - mov(t, V[2] - 0.2, 0.7)) * out, all = mov(t, 13.0, 1.0), only = mov(t, V[1] + 0.6, 0.8), last = mov(t, V[1] + 9.3, 0.6);
  D.pairs.forEach((p, i) => {
    if (seen <= 0) { for (const e of [T.sh[i], T.sw[i], T.ct[i], T.cw[i]]) put(e, 0, 0, { o: 0 }); return; }
    const k = S / p.side, x0 = PX[i], late = i ? mov(t, V[1] + 3.3, 0.5) : 1;
    g.save(); g.beginPath(); g.roundRect(x0, PY, S, S, 14); g.clip(); g.globalAlpha = seen; g.fillStyle = "#000"; g.fillRect(x0, PY, S, S);
    g.globalAlpha = seen * L(0.9, 0.4, mov(t, V[0] + 2.8, 1.2)); g.drawImage(T.img[i], x0, PY, S, S);
    for (const c of p.cells) {
      const tum = c[2] === "Epithelial", on = V[0] + (AT[c[2]] ?? 99) - 3.0, e = Math.max(mov(t, on, 0.6), all), a = e * (tum ? 1 : L(1, 0.13, only * late));
      if (a <= 0.01) continue;
      g.globalAlpha = seen * a; g.fillStyle = D.colors[c[2]]; g.beginPath(); g.arc(x0 + c[0] * k, PY + c[1] * k, L(2.7, 3.2, tum ? only : 0), 0, 7); g.fill();
    }
    g.restore(); g.globalAlpha = seen * 0.16; g.strokeStyle = "#ffffff"; g.lineWidth = 1.5; g.beginPath(); g.roundRect(x0, PY, S, S, 14); g.stroke(); g.globalAlpha = 1;
    const mid = x0 + S / 2, a1 = V[1] + (i ? 4.0 : 1.4), gone = 1 - mov(t, V[1] + 8.8, 0.4);
    put(T.sh[i], mid, 900, { o: dec(t, a1, 0.5) * gone * seen }); put(T.sw[i], mid, 975, { o: dec(t, a1 + 0.2, 0.5) * gone * seen });
    put(T.ct[i], mid, 900, { o: last * seen }); put(T.cw[i], mid, 975, { o: last * seen });
  });
  T.key.forEach((q, i) => put(q.e, 330 + i * 315, 900, { o: mov(t, V[0] + AT[q.k] - 3.0, 0.5) * (1 - mov(t, V[1] - 0.2, 0.5)) * out }));
  [3.25, 6.0, 8.4].forEach((s, i) => { const y = 330 + i * 190, o = dec(t, V[2] + s, 0.6) * out; put(T.m[i].a, 640, y, { ax: 0, o }); put(T.m[i].b, 640, y + 66, { ax: 0, o: dec(t, V[2] + s + 0.5, 0.5) * out }); });
}

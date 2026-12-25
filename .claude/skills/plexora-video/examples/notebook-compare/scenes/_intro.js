// ================================ opening ===================================
// Narration a01-a05 at 3.3, 11.9, 20.4, 28.2, 42.6
const AT = { ttl: 0.3, tiles: 3.0, a01: 3.3, cells: 13.7, imgs: 15.6, pats: 18.1, no1: 22.5, no2: 24.0, yes: 25.6, two: 31.2, three: 34.8, four: 38.2, out: 49.3 };
const HUE = { dMMR: "#e9c25a", pMMR: "#8fa0b5", "pMMR, recurred": "#8fa0b5", "pMMR, no recurrence": "#5fc2a6", Absent: "#5f6b7a", Mild: "#7d93b8", Moderate: "#b99be0", Marked: "#ff8f6b" };
const ORDER = { mmr: ["pMMR", "dMMR"], group: ["pMMR, recurred", "pMMR, no recurrence", "dMMR"], til: ["Absent", "Mild", "Moderate", "Marked"] };
const SAY = { pMMR: ["Can repair", "pMMR"], dMMR: ["Can't repair", "dMMR"], "pMMR, recurred": ["Came back", "pMMR"], "pMMR, no recurrence": ["Did not come back", "pMMR"], Absent: ["Absent", ""], Mild: ["Mild", ""], Moderate: ["Moderate", ""], Marked: ["Marked", ""] };
const span = (n, w) => Array.from({ length: n }, (_, i) => 960 + (i - (n - 1) / 2) * w);
function columns(key) {                       // where each patient's dot stands when the patients are split by `key`
  const names = ORDER[key], xs = span(names.length, names.length === 2 ? 640 : names.length === 3 ? 520 : 420), at = {};
  names.forEach((name, c) => { const list = D.patients.filter((p) => p[key] === name), W = list.length > 12 ? 6 : 5; list.forEach((p, i) => { const row = Math.floor(i / W), n = Math.min(W, list.length - row * W); at[p.id] = [xs[c] + ((i % W) - (n - 1) / 2) * 62, 440 + row * 62]; }); });
  return { names, xs, at };
}
function buildIntro() {
  T.ttl = add($(`<div class="ttl"><div class="lab"><i></i><span>Plexora · Single-cell analysis</span><i></i></div><div class="main">${words("Compare groups")}</div></div>`));
  T.img = Object.fromEntries(D.images.map((q) => { const i = new Image(); i.src = `${A}t_${q.id}.png`; document.body.appendChild(i); i.style.display = "none"; return [q.id, i]; }));
  T.n = [["cells", D.cells.toLocaleString("en-US")], ["pieces of tissue", String(D.images.length)], ["patients", String(D.patients.length)]].map(([a, b]) => ({ n: lbl("num", b), a: lbl("name", a) }));
  T.q = lbl("call gold", "Sample size");
  // the tiles: 11 a row; a patient's second piece slides under the first
  T.home = {}; D.images.forEach((q, i) => { const c = i % 11, r = Math.floor(i / 11), n = Math.min(11, D.images.length - r * 11); T.home[q.id] = [960 + (c - (n - 1) / 2) * 148, 250 + r * 148]; });
  T.pat = {}; D.patients.forEach((p, i) => { T.pat[p.id] = [960 + ((i % 11) - 5) * 148, 324 + Math.floor(i / 11) * 148]; });
  T.co = { mmr: columns("mmr"), group: columns("group"), til: columns("til") };
  T.h = { mmr: lbl("call", "Two groups"), group: lbl("call", "Three groups"), til: lbl("call", "Four groups") };
  T.hs = { mmr: lbl("name", "Can the tumor repair its DNA?"), group: lbl("name", "And did the cancer come back?"), til: lbl("name", "How many immune cells did the pathologist see?") };
  Object.values(T.hs).forEach((e) => { e.style.color = "#9aa4ae"; });
  T.g = {}; for (const k of Object.keys(ORDER)) T.g[k] = ORDER[k].map((name) => ({ a: lbl("name", SAY[name][0]), b: lbl("sub", SAY[name][1]), n: lbl("num", String(D.patients.filter((p) => p[k] === name).length)) }));
  return Promise.all(Object.values(T.img).map((i) => i.decode()));
}
function intro(t) {
  const g = cx, out = 1 - acc(t, AT.out, 0.5); g.clearRect(0, 0, 1920, 1080);
  const go = acc(t, 2.7, 0.5);
  T.ttl.querySelectorAll(".lab i").forEach((i) => { i.style.width = `${56 * dec(t, 0.15, 0.5)}px`; });
  T.ttl.querySelector(".lab").style.opacity = String(dec(t, 0.2, 0.4) * (1 - go)); rise(T.ttl, t, 0.3, 2.6); put(T.ttl, 960, 510);
  const join = mov(t, AT.pats, 1.2), dots = mov(t, AT.two - 0.2, 0.9), dimTitle = L(0.16, 1, go);
  const hue = mov(t, AT.two + 0.6, 0.5), e3 = mov(t, AT.three, 1.1), e4 = mov(t, AT.four, 1.1);
  const seen = new Set();
  D.images.forEach((q, i) => {
    const second = seen.has(q.p); seen.add(q.p);
    const on = dec(t, 0.1 + i * 0.03, 0.9), [hx, hy] = T.home[q.id], [px, py] = T.pat[q.p], shift = second ? [14, 14] : [0, 0];
    let x = L(hx, px + shift[0] * (1 - dots), join), y = L(hy, py + shift[1] * (1 - dots), join);
    const c2 = T.co.mmr.at[q.p], c3 = T.co.group.at[q.p], c4 = T.co.til.at[q.p];
    x = L(x, L(L(c2[0], c3[0], e3), c4[0], e4), dots); y = L(y, L(L(c2[1], c3[1], e3), c4[1], e4), dots);
    const s = L(L(136, 118, join), 44, dots) * on, a = on * dimTitle * out; if (second && dots > 0.98) return;
    g.save(); g.globalAlpha = a * (second ? 1 - dots : 1); g.beginPath(); g.roundRect(x - s / 2, y - s / 2, s, s, L(8, 22, dots)); g.clip();
    g.fillStyle = "#0a0c0f"; g.fillRect(x - s / 2, y - s / 2, s, s); g.globalAlpha *= 1 - dots; g.drawImage(T.img[q.id], x - s / 2, y - s / 2, s, s); g.globalAlpha = a * dots * (second ? 0 : 1);
    if (dots > 0) { const p = D.patients.find((v) => v.id === q.p); g.fillStyle = mix("#c3ccd8", hexOf(mix(hexOf(mix(HUE[p.mmr], HUE[p.group], e3)), HUE[p.til], e4)), hue); g.fillRect(x - s / 2, y - s / 2, s, s); }
    g.restore();
    if (!second && join > 0 && dots < 1) { g.globalAlpha = a * join * (1 - dots) * 0.5; g.strokeStyle = "#fff"; g.lineWidth = 1.2; g.beginPath(); g.roundRect(x - s / 2, y - s / 2, s, s, 8); g.stroke(); g.globalAlpha = 1; }
  });
  const oN = out * (1 - acc(t, AT.two - 0.5, 0.4));
  T.n.forEach((q, i) => {
    const t0 = [AT.cells, AT.imgs, AT.pats][i], x = [380, 960, 1540][i], cross = [AT.no1, AT.no2, 1e9][i], off = mov(t, cross, 0.4), win = i === 2 ? mov(t, AT.yes, 0.5) : 0, o = dec(t, t0, 0.5) * oN * (1 - 0.6 * off);
    q.n.style.color = win ? mix("#eef1f4", "#e9c25a", win) : "#eef1f4"; put(q.n, x, 888, { o }); put(q.a, x, 962, { o });
    if (off > 0) line(g, x - q.n.offsetWidth / 2 - 10, 892, x - q.n.offsetWidth / 2 - 10 + (q.n.offsetWidth + 20) * off, 892, "#ff7a6b", 4, oN);
  });
  put(T.q, 960, 130, { o: dec(t, AT.no1 - 1.6, 0.5) * oN });
  const when = { mmr: [AT.two, AT.three], group: [AT.three, AT.four], til: [AT.four, 1e9] };
  for (const k of Object.keys(when)) {
    const [t0, t1] = when[k], o = dec(t, t0, 0.6) * (1 - acc(t, t1 - 0.15, 0.3)) * out; put(T.h[k], 960, 150, { o }); put(T.hs[k], 960, 222, { o: dec(t, t0 + 0.4, 0.6) * (1 - acc(t, t1 - 0.15, 0.3)) * out });
    T.g[k].forEach((q, i) => { const x = T.co[k].xs[i], u = dec(t, t0 + 0.9 + i * 0.25, 0.5) * (1 - acc(t, t1 - 0.15, 0.3)) * out; put(q.a, x, 340, { o: u }); put(q.b, x, 376, { o: u }); put(q.n, x, 800, { o: u }); });
  }
}

// ================================ what may be said ===================================
// Narration h01 h02 at 0.5, 12.6
const CT = [[1.9, 5.3], [8.6, 9.8], [12.6, 14.3], [15.7, 19.3]], CO = 23.0;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("T cells and macrophages gather in the same places.", "Yes. More than chance, across 33 patients", "keep"), say("They work together.", "We don't know. We only saw where they are", "out"),
    say("Blood vessels bring them in.", "We didn't see that", "out"), say("Tumors on the right have weaker blood vessel hotspots.", "That could just be fewer blood vessels", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "50px"; });
}
function claim(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4);
  T.s.forEach((q, i) => { const y = 220 + i * 190; put(q.a, 220, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 220, y + 74, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
}

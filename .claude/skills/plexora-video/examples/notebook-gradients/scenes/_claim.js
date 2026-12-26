// ================================ what may be said ===================================
// Narration h01 h02 at 0.5, 13.2
const CT = [[1.9, 4.6], [7.7, 9.0], [13.2, 15.3], [17.6, 20.2]], CO = 24.0;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("Macrophages near the tumor carry more PD-L1.", "Yes. A small change, in 24 of 33 patients", "keep"), say("The tumor switches it on.", "We don't know. This shows where, not why", "out"),
    say("T cells near the tumor make Pan-CK.", "No. That's light from the tumor", "out"), say("It's steeper when the tumor can't repair its DNA.", "A lead. 5 patients against 28, adjusted p 0.08", "lead")];
  T.s.forEach((q) => { q.a.style.fontSize = "50px"; });
}
function claim(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4);
  T.s.forEach((q, i) => { const y = 220 + i * 190; put(q.a, 220, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 220, y + 74, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
}

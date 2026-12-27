// ================================ what may be said ===================================
// Narration h01 h02 at 0.5 and H2; the times are when each line, and its answer, is said
const CT = [[1.8, 6.7], [10.1, 12.8], [15.1, 18.3], [21.2, 24.1]], CO = 26.6;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("Tregs and CD4 T cells: a smaller part of the mix in the tumor.", "Yes. Across 32 patients", "keep"), say("The tumor region is full of tumor cells.", "True, but we drew it that way", "out"),
    say("CD8 T cells get in just as easily.", "We can't say that. We just don't see a difference", "out"), say("T cells turn on Pan-CK in the tumor.", "No. It's the light from next door", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "50px"; });
}
function claim(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4);
  T.s.forEach((q, i) => { const y = 220 + i * 190; put(q.a, 220, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 220, y + 74, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
}

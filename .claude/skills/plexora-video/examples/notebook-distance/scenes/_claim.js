// ================================ what may be said ===================================
// Narration h02 h03 at 0.5, 13.3
const CT = [[1.8, 6.0], [6.8, 8.6], [13.5, 18.2], [23.2, 26.4]], CO = 29.4;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("T cells are farther from the tumor than chance, in all 33 patients.", "Yes", "keep"), say("The tumor is pushing them away.", "We don't know. We measured where, not why", "out"),
    say("The nearest CD8 T cell is closer when the tumor can't repair its DNA.", "There are more of them. Against chance, it's gone", "out"), say("Macrophages are closer to those tumors.", "Not yet. It needs more patients", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "50px"; });
}
function claim(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4);
  T.s.forEach((q, i) => { const y = 220 + i * 190; put(q.a, 220, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 220, y + 74, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
}

// ================================ what may be said ===================================
// Narration h03 h04 at 0.5, 13.7
const CT = [[1.9, 6.9], [8.0, 9.7], [13.9, 16.9], [20.0, 23.6]], CO = 28.0;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("CD8 T cells are next to tumor less than chance, in all 33 patients.", "Yes", "keep"), say("The tumor is keeping them out.", "We don't know. We measured where, not why", "out"),
    say("CD4 and CD8 T cells are talking to each other.", "No. They are neighbors", "out"), say("Macrophages are closer to tumors that can't repair their DNA.", "Not yet. It needs more patients", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "50px"; });
}
function claim(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4);
  T.s.forEach((q, i) => { const y = 220 + i * 190; put(q.a, 220, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 220, y + 74, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
}

// ================================ what may be said ===================================
// Narration h01 h02 (the take's `voice`)
const CT = [[2.0, 8.1], [9.1, 12.1], [15.2, 18.0], [22.5, 25.3]], CO = 28.4;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("Within 30 µm, the tumor's edge has its own mix of cells, in all 33 patients.", "Yes", "keep"), say("Domain 0 is a normal part of this cancer.", "No. More than half of it is one person", "out"),
    say("Cells in one neighborhood are working together.", "We don't know. They live in the same kind of place", "out"), say("There is less B cell area when the cancer comes back.", "A lead. Test it in more patients", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "50px"; });
}
function claim(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4);
  T.s.forEach((q, i) => { const y = 220 + i * 190; put(q.a, 220, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 220, y + 74, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
}

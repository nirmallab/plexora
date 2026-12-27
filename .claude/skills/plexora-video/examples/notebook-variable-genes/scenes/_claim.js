// ================================ what may be said ===================================
// Narration i01 i02 at 0.5 and 15.8; the times are when each line, and its answer, is said
const CT = [[1.8, 3.6], [6.9, 9.8], [15.9, 18.0], [21.6, 23.7]], CO = 28.2;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("PIGR has a place.", "Yes, but it's the epithelial cells' place", "keep"), say("KRT20 has a place of its own.", "Yes. Past the controls across 9 patients, cell types taken out", "keep"),
    say("Epithelial cells make antibodies.", "This can't show that. Probably a leak from the cells next door", "out"), say("IBD changes these patterns.", "We can't tell. Only three healthy people", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "50px"; });
}
function claim(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4);
  T.s.forEach((q, i) => { const y = 220 + i * 190; put(q.a, 220, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 220, y + 74, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
}

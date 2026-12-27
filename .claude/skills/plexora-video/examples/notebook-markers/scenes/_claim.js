// ================================ what may be said ===================================
// Narration j01 j02 at 0.5 and 12.9; the times are when each line, and its answer, is said
const CT = [[0.5 + 1.4, 3.8], [7.0, 9.5], [13.0, 16.0], [19.4, 22.6]], CO = 28.2;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("Cluster 8 is epithelial.", "Yes. Its markers hold in all nine people", "keep"), say("Cluster 6 is a cell type of its own.", "We can't say. No gene sets it apart", "out"),
    say("OLFM4 goes up in IBD.", "Not yet. A lead, with only three healthy people", "out"), say("The clusters are real, because they have markers.", "No. They were made from these same genes", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "50px"; });
}
function claim(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4);
  T.s.forEach((q, i) => { const y = 220 + i * 190; put(q.a, 220, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 220, y + 74, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
}

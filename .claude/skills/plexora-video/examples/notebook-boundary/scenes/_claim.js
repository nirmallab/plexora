// ================================ what may be said ===================================
// Narration h01 h02 at 0.5 and H2; the times are when each line, and its answer, is said
const CT = [[1.8, 4.6], [8.6, 10.4], [14.6, 16.4], [19.7, 22.1]], CO = 26.4;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("T cells are thinner just outside the tumor.", "Yes. Most patients agree, and it held when the line moved", "keep"), say("The tumor pushes them away.", "We don't know. We saw where they are, not why", "out"),
    say("CD8 T cells never get in.", "No. Some do, and in some patients many do", "out"), say("DNA repair makes no difference.", "We can't tell. Only five patients in that group", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "50px"; });
}
function claim(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4);
  T.s.forEach((q, i) => { const y = 220 + i * 190; put(q.a, 220, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 220, y + 74, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
}

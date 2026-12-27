// ================================ what may be said ===================================
// Narration h01 h02 at 0.5 and 14.0; the times are when each line, and its answer, is said
const CT = [[1.8, 6.4], [7.4, 10.1], [14.6, 26.9]], CO = 31.0;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("CD8 T cells are a bigger share when repair is broken.", "Yes", "keep"), say("There are more of them in each mm².", "Not shown. Only five patients in that group", "out"),
    say("One image stands for the whole tumor.", "No. Two pieces of patient P23: 74% and 49% tumor cells", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "54px"; });
}
function claim(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4);
  T.s.forEach((q, i) => { const y = 270 + i * 220; put(q.a, 220, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 220, y + 78, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
}

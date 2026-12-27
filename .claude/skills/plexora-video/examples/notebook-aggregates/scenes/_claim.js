// ================================ what may be said ===================================
// Narration h01 h02 at 0.5 and 14.7; the times are when each line, and its answer, is said
const CT = [[1.8, 3.9], [7.3, 9.7], [14.8, 17.9]], CO = 27.7;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("Lymphocytes gather in patches.", "Yes. More than by chance, in most patients", "keep"), say("They gather more when repair is broken.", "Not shown. Only five patients in that group", "out"),
    say("These are tertiary lymphoid structures.", "We can't tell. This finds the crowd, not what's built in it", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "54px"; });
}
function claim(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4);
  T.s.forEach((q, i) => { const y = 270 + i * 220; put(q.a, 220, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 220, y + 78, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
}

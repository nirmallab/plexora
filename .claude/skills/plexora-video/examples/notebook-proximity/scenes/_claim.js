// ================================ what may be said ===================================
// Narration h01 h02 at 0.5 and H2; the times are when each line, and its answer, is said
const CT = [[1.7, 3.7], [7.3, 8.7], [12.0, 13.3], [16.0, 18.3]], CO = 21.8;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("The three share the same spots.", "Yes. A little more than by chance, in 26 of 29 patients", "keep"), say("They gather a lot.", "No. Most of that was the tumor, keeping them out", "out"),
    say("They work together.", "We don't know. Close isn't talking", "out"), say("Broken repair pulls them apart.", "A lead. Only five patients in that group", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "50px"; });
}
function claim(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4);
  T.s.forEach((q, i) => { const y = 220 + i * 190; put(q.a, 220, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 220, y + 74, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
}

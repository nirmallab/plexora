// ================================ what may be said ===================================
// Narration i01 at 0.5 and i02 at 12.4; the times are when each line, and its answer, is said
const CT = [[1.8, 3.7], [6.9, 8.8], [12.5, 14.3], [19.6, 23.4]], CO = 26.8;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("The samples mix better now.", `Yes. ${D.strength[0].mixing}% → ${D.strength[2].mixing}%`, "keep"), say("We only took out the lab.", "We can't say. Every sample is its own person", "out"),
    say("The cell types stayed apart.", "Most of them. IgA and IgG plasma cells moved together", "keep"), say("Healthy and sick look the same now, so there's no difference.", "No. Making them look alike was the whole job", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "50px"; });
}
function claim(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4);
  T.s.forEach((q, i) => { const y = 220 + i * 190; put(q.a, 220, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 220, y + 74, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
}

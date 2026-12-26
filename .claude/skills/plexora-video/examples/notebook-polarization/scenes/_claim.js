// ================================ what may be said ===================================
// Narration h01 h02 at 0.5, 16.5
const CT = [[1.8, 4.7], [10.4, 13.0], [16.5, 18.9], [22.5, 23.0]], CO = 26.4;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("PD-1 leans toward PD-L1.", "A lead. 15 of 17 images agree, but it did not pass across patients", "keep"), say("PD-1 is braking those T cells.", "We don't know. We saw where it sits, not what it does", "out"),
    say("Tumor cells reach for T cells.", "No. That's the edge of the nest", "out"), say("It's the same in both groups.", "We can't tell. Too few patients could be measured", "out")];
  T.s.forEach((q) => { q.a.style.fontSize = "50px"; });
}
function claim(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4);
  T.s.forEach((q, i) => { const y = 220 + i * 190; put(q.a, 220, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 220, y + 74, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
}

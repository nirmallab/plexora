// ================================ what may be said ===================================
// Narration i01 at 0.5, i02 at 13.6; the times are when each line, and its answer, is said
const CT = [[1.8, 5.4], [7.9, 10.1], [13.7, 16.9]], CO = 24.8;
function buildClaim() {
  const say = (a, tag, cls) => ({ a: lbl("call", a), b: lbl("tag " + cls, tag) });
  T.s = [say("CD8 T cells are higher in the deficient tumors.", "Yes. It holds all three ways", "keep"), say("We looked at ten deficient tumors.", "No. Five patients, two images each", "out"), say("A mixed model turns five patients into ten.", "No. Only more patients do", "out")];
}
function claim(t) {
  cx.clearRect(0, 0, 1920, 1080); const out = 1 - acc(t, CO, 0.4);
  T.s.forEach((q, i) => { const y = 270 + i * 210; put(q.a, 300, y, { ax: 0, o: dec(t, CT[i][0], 0.6) * out }); put(q.b, 300, y + 78, { ax: 0, o: dec(t, CT[i][1], 0.5) * out }); });
}

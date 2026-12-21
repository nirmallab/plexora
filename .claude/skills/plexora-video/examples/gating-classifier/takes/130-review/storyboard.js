// Part 2, chapter 3: Review uncertain cells. The app flies to each amber cell (the
// image camera hands the view to it: "free"); keys CLF.REVIEW, one per cell, then
// Esc. Starts from 120's labels. Narration n01-n02. UI: #clf_review_button, #clf_review_bar.
const keys = CLF.REVIEW.map((k, i) => [5.0 + i * 1.6, { do: "key", key: k }]);
PV.story({
  duration: 13.4, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [HOECHST, ["CD68", "#ff2b2b", [454, 1500]]], 1);
    h.ctrl.setGateMarker("CD68", { force: true });
    UI.outlines(h);
    UI.imageCardOpen(false);
  },
  hud: hud(P2, 4, [[0.4, 3, "Review uncertain cells"]], 13.4),
  imagePoses: { field: CLF.FIELD },
  imageCam: [[0, "field"], [1.0, "free"]],
  voice: [[0.4, "n01"], [4.6, "n02"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.6, "#clf_review_button", { move: 0.8 }),
    [2.6, { do: "ring", sel: "#clf_review_bar", dur: 2.2 }],
    ...keys,
    [5.0 + CLF.REVIEW.length * 1.6, { do: "key", key: "Escape" }],
  ],
});

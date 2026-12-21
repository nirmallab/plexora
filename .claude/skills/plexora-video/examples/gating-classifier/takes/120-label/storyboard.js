// Part 2, chapter 2: correcting the calls. In the field, cells outlined only because
// a macrophage beside them carries the stain (CLF.NEG) are labelled Negative by real
// clicks; the last is clicked again (label removed) and once more (back); Esc stops;
// Positive pointed at. Starts from the wand's run (110, or prep "clf wand").
// Narration m01-m03. UI: #clf_negative_button, #clf_positive_button.
const N = CLF.NEG;
const clicks = [];
N.slice(0, 5).forEach(([x, y], k) => clicks.push(...PV.tap(10.0 + k * 0.75, UI.cell(x, y), { move: 0.45, pause: 0.15, ring: false })));
PV.story({
  duration: 19.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [HOECHST, ["CD68", "#ff2b2b", [454, 1500]]], 1);
    h.ctrl.setGateMarker("CD68", { force: true });
    UI.outlines(h);
    UI.imageCardOpen(false);
  },
  hud: hud(P2, 4, [[0.4, 2, "Correct the calls"]], 19.6),
  imagePoses: { field: CLF.FIELD },
  imageCam: [[0, "field"]],
  voice: [[0.4, "m01"], [8.5, "m02"], [15.4, "m03"]],
  cues: [
    [0, { do: "cursor", show: true }],
    // "These cells are outlined, but the stain belongs to the macrophage beside them."
    [2.6, { do: "move", to: UI.cell(...N[0]), dur: 1.0 }],
    [4.4, { do: "move", to: UI.cell(...N[3]), dur: 0.9 }],
    [6.0, { do: "move", to: UI.cell(...N[4]), dur: 0.9 }],
    // "Press Negative, and click them."
    ...PV.tap(8.6, "#clf_negative_button", { move: 0.8 }),
    ...clicks,
    // "Click a cell again to remove its label." (and back)
    ...PV.tap(14.0, UI.cell(...N[4]), { move: 0.3, pause: 0.15, ring: false }),
    ...PV.tap(14.7, UI.cell(...N[4]), { move: 0.1, pause: 0.25, ring: false }),
    [15.3, { do: "key", key: "Escape" }],
    // "Positive works the same way, for real cells the calls have missed."
    [15.8, { do: "move", to: "#clf_positive_button", dur: 0.9 }],
    [16.1, { do: "ring", sel: "#clf_positive_button", dur: 2.4 }],
  ],
});

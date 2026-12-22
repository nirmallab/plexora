// Chapter 5: overlays. ⌘-click picks panel C (the tumour edge) out of the layout group;
// Open Viewer is pressed, not sent: it loads the viewer, which take 75 opens with the
// same note the canvas leaves (prep.mjs pending). Narration k01.
PV.story({
  duration: 6.8, hd: false,
  hud: hud(LABEL, N, [[0.4, 5, "Overlays"]], 6.8),
  screenPoses: { PC: [950, 700, 1.5], TOPI: [1700, 300, 1.8] },
  screenCam: [[0, "F"], [0.5, "F"], [1.1, "PC"], [2.0, "PC"], [2.6, "TOPI"], [6.8, "TOPI"]],
  voice: [[0.5, "k01"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [0.2, { do: "move", to: [1400, 640], dur: 0.4 }],
    [0.6, { do: "click" }],
    ...PV.tap(0.8, UI.inPanel(2, 0.5, 0.5), { move: 0.8, ring: false, mod: "Meta" }),
    ...PV.tap(2.6, UI.openViewer, { move: 0.8, press: true }),
  ],
});

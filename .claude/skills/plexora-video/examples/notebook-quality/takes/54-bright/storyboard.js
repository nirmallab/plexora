// Bright in every marker: the page, before the two pictures of 55. Narration e07.
PV.story({
  duration: 5.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 5.0, 0.2),
  async setup() { await openReview("bright", { image: "Sample_5" }); },
  screenPoses: { DEC: [972, 450, 1.45] },
  screenCam: [[0, "F"], [0.4, "F"], [1.4, "DEC"], [5.0, "DEC"]],
  voice: [[0.4, "e07"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [1.6, { do: "ring", sel: UI.suggest, dur: 2.8, focus: false }],
    [1.6, { do: "move", to: UI.suggest, dur: 1.0 }],
  ],
});

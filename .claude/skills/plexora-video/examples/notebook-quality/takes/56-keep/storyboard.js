// Bright in every marker kept, then Saturated (nothing here). Narration e09-e10.
PV.story({
  duration: 16.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 16.0, 0.2),
  async setup() { await openReview("bright", { image: "Sample_5" }); },
  screenPoses: { DEC: [972, 450, 1.45] },
  screenCam: [[0, "DEC"], [14.6, "DEC"], [15.6, "F"], [16.0, "F"]],
  voice: [[0.4, "e09"], [8.4, "e10"]],
  cues: [
    [0.1, { do: "cursor", show: true }],
    [0.6, { do: "move", to: UI.exclude, dur: 1.0 }],
    [1.2, { do: "ring", sel: UI.exclude, dur: 1.8 }],
    [3.2, { do: "ring", sel: UI.keep, dur: 1.8 }],
    ...PV.tap(4.6, UI.keep, { move: 0.8, ring: false }),
    ...PV.tap(6.6, UI.next, { move: 0.9 }),
    [8.8, { do: "move", to: [1240, 640], dur: 0.8 }],
  ],
});

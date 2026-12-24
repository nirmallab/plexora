// Tissue edge: the suggestion, Refine, Exclude; then Tissue fragments. Narration f06-f07.
PV.story({
  duration: 18.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 18.6, 0.2),
  async setup() { await openReview("edge", { image: "Sample_5" }); },
  screenPoses: { DEC: [972, 470, 1.45], LIST: [972, 570, 1.45] },
  screenCam: [[0, "F"], [0.4, "F"], [1.3, "DEC"], [5.0, "DEC"], [5.9, "LIST"], [8.3, "LIST"], [9.1, "DEC"], [17.4, "DEC"], [18.3, "F"], [18.6, "F"]],
  voice: [[0.4, "f06"], [12.0, "f07"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [1.4, { do: "ring", sel: UI.suggest, dur: 2.4, focus: false }],
    [1.4, { do: "move", to: UI.suggest, dur: 0.9 }],
    ...PV.tap(4.4, UI.refine, { move: 0.8 }),
    [6.2, { do: "ring", sel: ".sm-qr-refine-list", dur: 2.4, focus: false }],
    [6.0, { do: "move", to: ".sm-qr-refine-row", dur: 0.7 }],
    ...PV.tap(8.6, UI.exclude, { move: 0.8 }),
    ...PV.tap(10.6, UI.next, { move: 0.8 }),
    ...PV.tap(15.0, UI.exclude, { move: 0.9 }),
  ],
});

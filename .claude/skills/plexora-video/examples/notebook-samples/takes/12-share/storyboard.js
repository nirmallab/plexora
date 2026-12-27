// The share of each cell type, image by image, in order. Narration b02. State P1
PV.story({
  duration: 18.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 18.6, { from: -1, at: "bottom-left" }),
  screenPoses: { WIDE: [1152, 560, 1.25], RES: [950, 410, 1.6] },
  screenCam: [[0, "WIDE"], [10.8, "WIDE"], [11.8, "RES"], [18.6, "RES"]],
  voice: [[0.5, "b02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(MIX), 110)]]),
  cues: [
    drivenBy("the views"), [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...tapAt(1.5, UI.view("Stacked share"), { move: 0.7 }), [1.7, { do: "wait", until: says(/Share of cells per image/), label: "the bars", max: 120 }],
    [2.3, { do: "move", to: [1440, 800], dur: 0.8 }],
    ...tapAt(9.2, UI.side("Order by"), { move: 0.7 }), ...tapAt(10.2, UI.opt("Epithelial"), { move: 0.5, ring: false }), [10.5, { do: "wait", until: says(/most Epithelial first/), label: "in order", max: 120 }],
    [10.8, { do: "move", to: [1500, 900], dur: 0.7 }],
    [14.8, { do: "ring", sel: UI.piece("Epithelial", "CRC_29"), dur: 1.5, focus: false }], [16.4, { do: "ring", sel: UI.piece("Epithelial", "CRC_39b"), dur: 1.8, focus: false }],
  ],
});

// The two tumors: the same share, then per mm². Narration c01 c02 c03. State P1
PV.story({
  duration: 44.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 44.6, { at: "bottom-left" }),
  screenPoses: { RES: [950, 410, 1.6], WIDE: [1152, 560, 1.25], SAY: [1310, 560, 1.6], TOP: [860, 330, 2.0] },
  screenCam: [[0, "RES"], [16.0, "RES"], [16.9, "WIDE"], [18.8, "WIDE"], [19.8, "RES"], [29.7, "RES"], [30.6, "WIDE"], [34.0, "WIDE"], [35.0, "TOP"], [44.6, "TOP"]],
  voice: [[0.5, "c01"], [16.2, "c02"], [34.3, "c03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(MIX), 110)]]),
  cues: [
    drivenBy("the two tumors", ...view("Stacked share"), ...pickOne("Order by", "Epithelial"), ...only("Images", TWO)), [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 900], dur: 0.05 }],
    [2.6, { do: "ring", sel: UI.piece("Epithelial", "CRC_05"), dur: 1.7, focus: false }], [4.4, { do: "ring", sel: UI.piece("Epithelial", "CRC_34b"), dur: 1.7, focus: false }],
    ...tapAt(18.3, UI.view("Cells per mm²"), { move: 0.9 }), [18.5, { do: "wait", until: says(/Cells per mm² of tissue/), label: "per mm²", max: 120 }], [18.9, { do: "move", to: [1500, 900], dur: 0.7 }],
    [22.0, { do: "ring", sel: UI.piece("Epithelial", "CRC_34b"), dur: 5.0, focus: false }], [27.4, { do: "ring", sel: UI.piece("Epithelial", "CRC_05"), dur: 2.4, focus: false }],
    ...tapAt(30.9, UI.acc("How to read this"), { move: 0.7 }),
    [31.5, { do: "ring", sel: UI.fact(/^(Computed)?\s*Epithelial is a smaller share/), dur: 2.4, focus: false }],
    [36.2, { do: "ring", sel: UI.text(MIX, /^\d+ images · Area/), dur: 6.6, focus: false }],
  ],
});

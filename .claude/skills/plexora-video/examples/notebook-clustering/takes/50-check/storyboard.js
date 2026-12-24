// Reading the names: the card, the wording, Images and Stable. Narration e01-e04. State C13
PV.story({
  duration: 37.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 37.0, { from: -1 }),
  screenPoses: { CARD: [1080, 520, 2.0], TAB: [950, 480, 1.72], END: [1130, 420, 1.72] },
  screenCam: [[0, "TAB"], [0.8, "TAB"], [2.0, "CARD"], [6.6, "CARD"], [7.6, "TAB"], [29.4, "TAB"], [30.6, "END"], [37.0, "END"]],
  voice: [[0.4, "e01"], [6.8, "e02"], [19.2, "e03"], [29.6, "e04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(UI.sugHead(0), 200)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1505, 560], dur: 0.05 }],
    [1.2, { do: "move", to: UI.sugCell(17, 1, ".sm-name-sug"), dur: 0.9 }],
    [6.6, { do: "move", to: [1505, 700], dur: 0.9 }],
    [9.2, { do: "ring", sel: UI.sugCell(1, 1, ".sm-name-sug"), dur: 2.2, focus: false }],
    [11.5, { do: "ring", sel: UI.sugCell(2, 1, ".sm-name-sug"), dur: 1.5, focus: false }],
    [12.9, { do: "ring", sel: UI.sugCell(4, 1, ".sm-name-sug"), dur: 2.2, focus: false }],
    [15.3, { do: "ring", sel: UI.sugCell(0, 1, ".sm-name-sug"), dur: 3.2, focus: false }],
    [21.8, { do: "ring", sel: UI.sugCol(4), dur: 3.2, focus: false }], [21.8, { do: "ring", sel: UI.sugCol(4, true), dur: 3.2, focus: false }],
    [25.2, { do: "ring", sel: UI.sugCol(5), dur: 3.8, focus: false }], [25.2, { do: "ring", sel: UI.sugCol(5, true), dur: 3.8, focus: false }],
    [29.4, { do: "call", fn: () => { document.querySelectorAll("[id^=pv-col-]").forEach((e) => e.remove()); } }],
    [29.8, { do: "ring", sel: UI.sug(12), dur: 6.6, focus: false }], [30.8, { do: "move", to: beside(UI.sugCell(12, 5), 10, 14), dur: 0.9 }],
  ],
});

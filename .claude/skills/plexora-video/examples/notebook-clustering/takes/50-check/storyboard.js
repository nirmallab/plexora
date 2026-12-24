// Reading the names: the card, the wording, Images and Stable. Narration e01-e04. State C10
PV.story({
  duration: 42.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 42.6),
  screenPoses: { CARD: [830, 480, 2.0], TAB: [950, 522, 1.75] },
  screenCam: [[0, "TAB"], [0.8, "TAB"], [2.0, "CARD"], [6.6, "CARD"], [7.6, "TAB"], [42.6, "TAB"]],
  voice: [[0.4, "e01"], [6.8, "e02"], [19.2, "e03"], [29.4, "e04"]],
  tracks: scrollEl(UI.main, [[0, 968]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1505, 560], dur: 0.05 }],
    [1.2, { do: "move", to: UI.sugCell(4, 1, ".sm-name-sug"), dur: 0.9 }],
    [6.6, { do: "move", to: [1505, 700], dur: 0.9 }],
    [9.2, { do: "ring", sel: UI.sugCell(15, 1, ".sm-name-sug"), dur: 2.2, focus: false }],
    [11.5, { do: "ring", sel: UI.sugCell(13, 1, ".sm-name-sug"), dur: 1.5, focus: false }],
    [12.9, { do: "ring", sel: UI.sugCell(19, 1, ".sm-name-sug"), dur: 2.2, focus: false }],
    [15.3, { do: "ring", sel: UI.sugCell(18, 1, ".sm-name-sug"), dur: 3.2, focus: false }],
    [20.8, { do: "ring", sel: UI.sugCol(4), dur: 3.7, focus: false }], [20.8, { do: "ring", sel: UI.sugCol(4, true), dur: 3.7, focus: false }],
    [24.9, { do: "ring", sel: UI.sugCol(5), dur: 3.9, focus: false }], [24.9, { do: "ring", sel: UI.sugCol(5, true), dur: 3.9, focus: false }],
    [29.2, { do: "call", fn: () => { document.querySelectorAll("[id^=pv-col-]").forEach((e) => e.remove()); } }],
    [29.8, { do: "ring", sel: UI.sug(4), dur: 11.6, focus: false }], [30.6, { do: "move", to: beside(UI.sugCell(4, 5), 10, 12), dur: 0.9 }],
    [36.2, { do: "move", to: [1505, 700], dur: 1.0 }],
    [33.6, { do: "ring", sel: UI.sug(19), dur: 7.8, focus: false }],
  ],
});

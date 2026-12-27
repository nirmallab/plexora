// Treg, patient by patient. Narration e01. State R2
PV.story({
  duration: 24.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 24.6),
  screenPoses: { RES: [950, 440, 1.4], RIGHT: [1130, 443, 1.42], LEFT: [790, 439, 1.55] },
  screenCam: [[0, "RES"], [0.6, "RES"], [1.7, "RIGHT"], [21.9, "RIGHT"], [22.9, "LEFT"], [24.6, "LEFT"]],
  voice: [[0.5, "e01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMPO), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: () => drawn()() && !!right(UI.plot(COMPO))()?._fullLayout, label: "both plots", max: 200 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 980], dur: 0.05 }],
    [3.3, { do: "ring", sel: right(UI.zone("x", 0, 1.0, 1.0, 1.09)), dur: 1.5, focus: false }], [5.0, { do: "ring", sel: right(UI.zone("y", -0.1, 0, 0, 1)), dur: 1.4, focus: false }],
    [6.6, { do: "ring", sel: right(UI.said(/same in both/)), dur: 2.0, focus: false }],
    [10.2, { do: "ring", sel: right(UI.data("under", 0.4, 14, -1.2, 5.4)), dur: 2.8, focus: false }],
    [13.6, { do: "ring", sel: right(patient(6.919, 42.857)), dur: 3.2, focus: false }], [17.2, { do: "ring", sel: right(patient(6.919, 42.857)), dur: 3.4, focus: false }],
    [22.9, { do: "ring", sel: UI.line(COMPO, "Treg"), dur: 1.6, focus: false }],
  ],
});

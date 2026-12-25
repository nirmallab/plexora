// Leave one out. Narration i01 i02. State C1
PV.story({
  duration: 23.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(7, 23.0),
  screenPoses: { RES: [950, 350, 1.55], SIDE: [1205, 380, 1.35], ROW: [950, 320, 1.7] },
  screenCam: [[0, "RES"], [1.6, "RES"], [2.6, "SIDE"], [4.4, "SIDE"], [5.6, "RES"], [11.6, "RES"], [12.8, "ROW"], [23.0, "ROW"]],
  voice: [[0.4, "i01"], [10.6, "i02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    ...PV.tap(2.2, UI.view("Leave one\\s*out"), { move: 1.0 }),
    [4.0, { do: "wait", until: drawn(/Without any one patient/), label: "Leave one out", max: 90 }],
    [4.8, { do: "move", to: [1240, 760], dur: 1.0 }],
    [13.0, { do: "ring", sel: UI.line(COMP, "CD8 T cell"), dur: 4.2, focus: false }],
    [17.8, { do: "ring", sel: UI.line(COMP, "Macrophage"), dur: 4.2, focus: false }],
  ],
});

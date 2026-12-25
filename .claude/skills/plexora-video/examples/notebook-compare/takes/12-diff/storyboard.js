// How to read Differences: rows, bars, the adjusted p, and the one result. Narration c01-c04. State C1
PV.story({
  duration: 47.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 47.4, { from: -1 }),
  screenPoses: { RES: [950, 350, 1.55], BAR: [900, 330, 1.75], P: [1010, 340, 1.75], ROW: [930, 320, 1.7] },
  screenCam: [[0, "RES"], [11.4, "RES"], [12.6, "BAR"], [20.2, "BAR"], [21.4, "P"], [35.0, "P"], [36.2, "ROW"], [47.4, "RES"]],
  voice: [[0.6, "c01"], [11.9, "c02"], [20.7, "c03"], [35.6, "c04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [1.7, { do: "ring", sel: UI.names, dur: 1.7, focus: false }],
    [3.6, { do: "ring", sel: UI.data("mid", -0.14, 0.14, -0.6, 10.6), dur: 2.2, focus: false }],
    [6.0, { do: "ring", sel: UI.data("right", 0.18, 4.2, -0.5, 10.5), dur: 2.4, focus: false }],
    [8.7, { do: "ring", sel: UI.data("left", -3.6, -0.18, -0.5, 10.5), dur: 2.4, focus: false }],
    [12.2, { do: "ring", sel: UI.line(COMP, "CD8 T cell"), dur: 2.6, focus: false }],
    [15.2, { do: "ring", sel: UI.line(COMP, "Unknown"), dur: 5.2, focus: false }],
    [21.0, { do: "ring", sel: UI.pcol, dur: 11.0, focus: false }],
    [35.8, { do: "ring", sel: UI.line(COMP, "CD8 T cell"), dur: 7.0, focus: false }],
  ],
});

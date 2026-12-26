// The second trap: blue over all cells, red inside the cells that make it. Narration e04. State G1
PV.story({
  duration: 12.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 12.6, { from: -1 }),
  screenPoses: { ROW: [930, 540, 1.8] },
  screenCam: [[0, "ROW"], [12.6, "ROW"]],
  voice: [[0.5, "e04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(TOOL), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(GRAD)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 940], dur: 0.05 }],
    [1.6, { do: "ring", sel: UI.box(GRAD, "FOXP3", "All cells"), dur: 10.0, focus: false }], [6.4, { do: "ring", sel: UI.box(GRAD, "FOXP3", "Treg"), dur: 5.4, focus: false }],
  ],
});

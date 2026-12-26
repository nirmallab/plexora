// The first trap: a marker only the tumor makes, red in every cell type. Narration e01. State G1
PV.story({
  duration: 17.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 17.4),
  screenPoses: { RES: [950, 445, 1.45], ROW: [930, 590, 1.85] },
  screenCam: [[0, "RES"], [2.0, "RES"], [3.2, "ROW"], [17.4, "ROW"]],
  voice: [[0.5, "e01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(TOOL), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(GRAD)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 940], dur: 0.05 }],
    [2.8, { do: "ring", sel: UI.line(GRAD, "Pan-CK", 1.001), dur: 10.4, focus: false }],
    [14.0, { do: "ring", sel: UI.box(GRAD, "Pan-CK", "Macrophage"), dur: 2.8, focus: false }],
  ],
});

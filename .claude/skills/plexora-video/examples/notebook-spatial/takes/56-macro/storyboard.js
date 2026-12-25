// What leads against chance: tumor and macrophages, patient by patient. Narration h08. State C3
PV.story({
  duration: 13.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 13.8, { from: -1 }),
  screenPoses: { ROW: [900, 330, 1.6], SIDE: [1130, 420, 1.3], RES: [950, 430, 1.45] },
  screenCam: [[0, "ROW"], [2.4, "ROW"], [3.4, "SIDE"], [5.0, "SIDE"], [6.0, "RES"], [13.8, "RES"]],
  voice: [[0.5, "h08"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1240, 640], dur: 0.05 }],
    [0.6, { do: "ring", sel: UI.line(COMP, "Epithelial to Macrophage"), dur: 2.2, focus: false }],
    ...PV.tap(2.8, UI.view("Samples"), { move: 1.0 }),
    [4.5, { do: "wait", until: () => /Epithelial to Macrophage in each sample/.test(step(COMP)().innerText), label: "Samples", max: 60 }],
    [4.9, { do: "move", to: [1320, 860], dur: 0.9 }],
  ],
});

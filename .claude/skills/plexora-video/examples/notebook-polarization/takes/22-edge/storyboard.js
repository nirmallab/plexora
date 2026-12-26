// By cell type, Pan-CK: a whole row of one color. Narration c04. State K0
PV.story({
  duration: 13.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 13.0, { from: -1 }),
  screenPoses: { ALL: [1130, 420, 1.3], PICK: [1130, 610, 1.3], ROW: [800, 400, 1.75] },
  screenCam: [[0, "ALL"], [2.4, "ALL"], [3.2, "PICK"], [4.9, "PICK"], [6.0, "ROW"], [13.0, "ROW"]],
  voice: [[0.5, "c04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(POLAR), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 640], dur: 0.05 }],
    ...PV.tap(1.0, UI.view("By cell type"), { move: 0.9 }), [2.3, { do: "wait", until: drawn(/in each cell type/), label: "By cell type", max: 60 }],
    ...PV.tap(2.6, UI.side("Marker"), { move: 0.7 }), ...PV.tap(3.9, UI.opt("Pan-CK"), { move: 0.6, ring: false }),
    [5.0, { do: "wait", until: drawn(/^[\s\S]*Pan-CK pointing/), label: "Pan-CK", max: 60 }],
    [5.2, { do: "move", to: [1240, 860], dur: 0.8 }],
    [6.6, { do: "ring", sel: UI.line(POLAR, "Epithelial", 1.001), dur: 6.0, focus: false }],
  ],
});

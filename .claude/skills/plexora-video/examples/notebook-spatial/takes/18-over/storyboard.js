// On the tissue: each CD8 T cell to its nearest tumor cell. Narration e03 e04. State D1
PV.story({
  duration: 25.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 25.6),
  screenPoses: { ALL: [1130, 420, 1.3], PICK: [800, 370, 1.7], IMG: [835, 500, 1.75], LEFT: [760, 470, 2.9], RIGHT: [1030, 470, 2.6] },
  screenCam: [[0, "ALL"], [3.9, "ALL"], [5.0, "PICK"], [10.4, "PICK"], [11.4, "IMG"], [13.6, "IMG"], [14.8, "LEFT"], [17.0, "LEFT"], [18.4, "RIGHT"], [25.6, "RIGHT"]],
  voice: [[0.4, "e03"], [12.0, "e04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(DIST), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.view("Image overlay")(), label: "the sidebar", max: 30 }],
    [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 640], dur: 0.05 }],
    ...PV.tap(1.8, UI.view("Image overlay"), { move: 1.1 }),
    [3.7, { do: "wait", until: imageUp(DIST), label: "the image", max: 60 }],
    ...PV.tap(4.7, UI.chip(DIST, 0), { move: 0.9, ring: false }),
    ...PV.tap(6.0, UI.opt("CD8 T cell"), { move: 0.7, ring: false }),
    ...PV.tap(7.4, UI.chip(DIST, 1), { move: 0.7, ring: false }),
    ...PV.tap(8.6, UI.opt("Epithelial"), { move: 0.7, ring: false }),
    [10.0, { do: "wait", until: () => /nearest Epithelial/.test(step(DIST)().innerText), label: "the pair", max: 60 }],
    [10.2, { do: "move", to: [1190, 860], dur: 0.9 }],
  ],
});

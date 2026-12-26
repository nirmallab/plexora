// Distribution: from CD8 T cells to every type, then split by MMR. Narration d03. State D1
PV.story({
  duration: 20.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 20.4, { from: -1 }),
  screenPoses: { SIDE: [1130, 400, 1.3], PLOT: [950, 455, 1.4] },
  screenCam: [[0, "SIDE"], [7.6, "SIDE"], [8.8, "PLOT"], [14.6, "PLOT"], [15.6, "SIDE"], [20.4, "SIDE"]],
  voice: [[0.5, "d03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(DIST), 110)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => !!UI.view("Matrix")(), () => press(UI.view("Matrix")()), drawn(/median distance to the nearest/i)), label: "Matrix, off film", max: 60 }],
    [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 640], dur: 0.05 }],
    ...PV.tap(1.6, UI.view("Distribution"), { move: 0.9 }),
    [3.2, { do: "wait", until: drawn(/from each cell to the nearest/), label: "Distribution", max: 60 }],
    [3.25, { do: "wait", until: drive(() => { const b = UI.acc("Data")(); return b.getAttribute("aria-expanded") === "true" || (press(b), false); }, () => true), label: "the sections", max: 20 }],
    ...PV.tap(4.0, UI.side("From"), { move: 0.7 }), ...PV.tap(5.4, UI.only("CD8 T cell"), { move: 0.7, ring: false }), ...PV.tap(6.5, vis(".sm-ui-picker .sm-ui-pop-x"), { move: 0.5, ring: false }),
    [7.2, { do: "wait", until: drawn(/from each CD8 T cell/), label: "from CD8", max: 60 }], [7.4, { do: "move", to: [1510, 900], dur: 0.8 }],
    ...PV.tap(15.8, UI.side("Split by"), { move: 0.8 }), ...PV.tap(17.0, UI.opt("MMR"), { move: 0.6, ring: false }),
    [18.2, { do: "wait", until: drawn(/split by MMR/), label: "split", max: 60 }], [18.4, { do: "move", to: [1510, 900], dur: 0.8 }],
  ],
});

// The distance itself: a common type is near everything, a rare one far. Narration d01 d02. State D1
PV.story({
  duration: 28.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 28.6),
  screenPoses: { SIDE: [1130, 400, 1.3], MAT: [760, 400, 1.95] },
  screenCam: [[0, "SIDE"], [3.0, "SIDE"], [4.2, "MAT"], [28.6, "MAT"]],
  voice: [[0.5, "d01"], [9.3, "d02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(DIST), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 640], dur: 0.05 }],
    ...PV.tap(1.0, UI.view("Matrix"), { move: 0.9 }),
    [2.7, { do: "wait", until: drawn(/median distance to the nearest/), label: "Matrix", max: 60 }],
    [2.9, { do: "move", to: [1190, 760], dur: 0.9 }],
    [4.4, { do: "ring", sel: UI.bar(DIST), dur: 4.4, focus: false }],
    [9.8, { do: "ring", sel: UI.column(DIST, "Macrophage"), dur: 3.4, focus: false }],
    [13.4, { do: "ring", sel: UI.column(DIST, "B cell"), dur: 3.2, focus: false }],
  ],
});

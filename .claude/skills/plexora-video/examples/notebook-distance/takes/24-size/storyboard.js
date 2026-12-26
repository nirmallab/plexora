// Many cell types: From and To, and the order. Narration c07. State D1
PV.story({
  duration: 12.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 12.6, { from: -1 }),
  screenPoses: { MAT: [760, 400, 1.95], SIDE: [1220, 440, 1.37] },
  screenCam: [[0, "MAT"], [0.6, "MAT"], [1.8, "SIDE"], [12.6, "SIDE"]],
  voice: [[0.5, "c07"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(DIST), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 760], dur: 0.05 }],
    [0.05, { do: "wait", until: drive(() => { const b = UI.acc("Data")(); return b.getAttribute("aria-expanded") === "true" || (press(b), false); }, () => true), label: "the sections", max: 20 }],
    [2.6, { do: "ring", sel: UI.side("From"), dur: 2.0, focus: false }], [3.6, { do: "ring", sel: UI.side("To"), dur: 2.0, focus: false }],
    ...PV.tap(6.0, UI.acc("Display"), { move: 0.7 }), ...PV.tap(7.4, UI.menu(/^Clustered$/), { move: 0.7 }),
    [9.4, { do: "move", to: [1240, 820], dur: 0.8 }],
  ],
});

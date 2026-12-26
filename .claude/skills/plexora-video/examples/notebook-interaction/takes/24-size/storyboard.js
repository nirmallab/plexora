// Many cell types: From and To, and the order. Narration c06. State J1
PV.story({
  duration: 13.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 13.2, { from: -1 }),
  screenPoses: { MAT: [760, 400, 1.95], SIDE: [1220, 440, 1.37] },
  screenCam: [[0, "MAT"], [0.6, "MAT"], [1.8, "SIDE"], [13.2, "SIDE"]],
  voice: [[0.5, "c06"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(INTER), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 760], dur: 0.05 }],
    [0.05, { do: "wait", until: drive(() => { const b = UI.acc("Data")(); return b.getAttribute("aria-expanded") === "true" || (press(b), false); }, () => true), label: "the sections", max: 20 }],
    [2.4, { do: "ring", sel: UI.side("From"), dur: 2.2, focus: false }], [3.6, { do: "ring", sel: UI.side("To"), dur: 2.2, focus: false }],
    ...PV.tap(6.2, UI.acc("Display"), { move: 0.7 }), ...PV.tap(7.7, UI.menu(/^Clustered$/), { move: 0.7 }),
    [9.6, { do: "move", to: [1240, 820], dur: 0.8 }],
  ],
});

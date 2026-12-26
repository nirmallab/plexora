// Across radii, computed. Narration f05. State J1
PV.story({
  duration: 11.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 11.6, { from: -1 }),
  screenPoses: { ALL: [1130, 420, 1.3], ASK: [900, 330, 1.7], RES: [950, 400, 1.5] },
  screenCam: [[0, "ALL"], [7.2, "ALL"], [8.2, "ASK"], [10.2, "ASK"], [10.3, "RES"], [11.6, "RES"]],
  voice: [[0.5, "f05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(INTER), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 860], dur: 0.05 }],
    ...PV.tap(5.2, UI.view("Across radii"), { move: 1.1 }),
    [7.1, { do: "wait", until: () => !!within(INTER, "button", /^Compute$/)(), label: "Across radii", max: 60 }],
    ...PV.tap(7.8, within(INTER, "button", /^Compute$/), { move: 1.0 }),
    [10.2, { do: "wait", until: drawn(/by radius/), label: "computing", max: 120 }],
    [10.3, { do: "move", to: [1500, 900], dur: 0.8 }],
  ],
});

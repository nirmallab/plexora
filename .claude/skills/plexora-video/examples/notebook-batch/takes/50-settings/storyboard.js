// Where Mixing strength is. Narration f01. State B
PV.story({
  duration: 11.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 11.0),
  screenPoses: { ALL: [1000, 400, 1.35], FORM: [950, 400, 1.6] },
  screenCam: [[0, "ALL"], [2.4, "ALL"], [3.4, "FORM"], [11.0, "FORM"]],
  voice: [[0.5, "f01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(BATCH), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => settled() && twoUp(), label: "both maps", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1000, 700], dur: 0.05 }],
    ...hit(1.6, UI.gear, { move: 0.8 }), ...hit(2.8, UI.more, { move: 0.8 }), [3.4, { do: "wait", until: () => !!UI.row(BATCH, "Mixing strength")(), label: "More settings", max: 30 }],
    [4.4, { do: "ring", sel: UI.row(BATCH, "Mixing strength"), dur: 5.6, focus: false }],
  ],
});

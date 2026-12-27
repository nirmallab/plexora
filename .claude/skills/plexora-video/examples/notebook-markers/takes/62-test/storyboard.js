// The settings: t-test or Wilcoxon. Narration g02. State M
PV.story({
  duration: 16.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 16.8, { from: -1 }),
  screenPoses: { TOP: [950, 340, 1.55] },
  screenCam: [[0, "TOP"], [16.8, "TOP"]],
  voice: [[0.4, "g02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 140)]]),
  cues: [
    [0.02, { do: "wait", until: bars, label: "the bars", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 800], dur: 0.05 }],
    ...hit(1.2, UI.gear, { move: 0.8 }), [1.6, { do: "wait", until: () => !!UI.more() || !!UI.row(GENES, "Test")(), label: "the settings", max: 60 }],
    ...hit(2.6, UI.more, { move: 0.6, ring: false }), [3.0, { do: "wait", until: () => !!UI.row(GENES, "Test")(), label: "Test", max: 60 }], [3.2, { do: "ring", sel: UI.row(GENES, "Test"), dur: 2.2, focus: false }],
    ...hit(6.2, within(GENES, "button, [role=radio]", /^Wilcoxon$/), { move: 0.7 }), [6.8, { do: "move", to: [1190, 700], dur: 0.8 }],
  ],
});

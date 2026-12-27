// More settings: Geary's C runs the other way. Narration g02. State K1, the settings opened off film
PV.story({
  duration: 7.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 7.8, { from: -1 }),
  screenPoses: { FORM: [950, 380, 1.6] },
  screenCam: [[0, "FORM"], [7.8, "FORM"]],
  voice: [[0.4, "g02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 140)]]),
  cues: [
    [0.02, { do: "wait", until: drive(() => { const b = UI.gear(); return !!b && press(b); }, () => !!UI.row(GENES, "Neighbors")(), () => { document.querySelector(UI.main).scrollTop = scrollTo(step(GENES), 140)(); return true; }, () => true), label: "the settings", max: 60 }],
    [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 760], dur: 0.05 }],
    ...PV.tap(0.4, () => within(GENES, "button", /^More settings/)(), { move: 0.6 }), [1.6, { do: "wait", until: () => !!UI.row(GENES, "Statistic")(), label: "More settings", max: 30 }], [1.8, { do: "ring", sel: UI.row(GENES, "Statistic"), dur: 4.8, focus: false }],
  ],
});

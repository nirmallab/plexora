// The same name on four of them: one area. Narration f04. State N3
TOOL = NAME;
PV.story({
  duration: 12.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 12.8, { from: -1 }),
  screenPoses: { FORM: [950, 470, 1.55], MAP: [900, 420, 1.7] },
  screenCam: [[0, "FORM"], [6.9, "FORM"], [8.0, "MAP"], [12.8, "MAP"]],
  voice: [[0.5, "f04"]],
  tracks: scrollEl(UI.main, [[0.03, scrollTo(step(NAME), 140)], [7.1, scrollTo(UI.maprow(/^T cell area/), 420)]], 0.9),
  cues: [
    [0.02, { do: "wait", until: drive(() => press(UI.gear()), () => !!UI.nameOf("domain_2")(), () => { document.querySelector(UI.main).scrollTop = scrollTo(step(NAME), 140)(); return true; }), label: "the names", max: 60 }],
    [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1340, 900], dur: 0.05 }],
    ...["domain_2", "domain_4", "domain_7", "domain_9"].map((d, i) => [3.6 + i * 0.45, { do: "ring", sel: UI.nameOf(d), dur: 3.0 - i * 0.45, focus: false }]),
    ...PV.tap(5.7, within(NAME, "button", /^Close settings$/), { move: 0.8 }),
    [6.9, { do: "wait", until: () => !!UI.maprow(/^T cell area/)() && drawn(/by named/)(), label: "the areas", max: 60 }],
    [7.0, { do: "move", to: [1340, 980], dur: 0.8 }],
    [8.3, { do: "ring", sel: UI.maprow(/^T cell area/), dur: 4.4, focus: false }],
  ],
});

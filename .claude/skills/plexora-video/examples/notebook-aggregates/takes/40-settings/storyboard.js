// The same test at other purities and radii. Narration f01. State P2
const ready = drive(drawn(), pressed(UI.view("Other settings")), () => !!UI.side("Cell type")(), ...chosen(UI.side("Cell type"), "Lymphocyte"), drawn(/at other settings/), () => true);
PV.story({
  duration: 22.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 22.6),
  screenPoses: { RES: [950, 400, 1.5] },
  screenCam: [[0, "RES"], [22.6, "RES"]],
  voice: [[0.5, "f01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(AGG), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: ready, label: "Other settings", max: 200 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [6.4, { do: "ring", sel: UI.zone("x", 0, 0.99, 1, 1.12), dur: 2.6, focus: false }],
    [10.0, { do: "ring", sel: UI.zone("low", 0.18, -0.02, 0.6, 0.98), dur: 3.8, focus: false }], [15.2, { do: "ring", sel: UI.zone("high", 0.9, 0.7, 1.03, 1.0), dur: 2.6, focus: false }],
  ],
});

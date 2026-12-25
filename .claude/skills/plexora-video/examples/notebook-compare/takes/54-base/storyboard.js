// A control: Against, in More settings. Narration g04 starts. State T1
PV.story({
  duration: 7.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 7.2, { from: -1 }),
  screenPoses: { FORM: [950, 350, 1.55] }, screenCam: [[0, "FORM"], [7.2, "FORM"]],
  voice: [[0.4, "g04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 156)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1530, 520], dur: 0.05 }],
    ...PV.tap(0.3, UI.gear, { move: 0.7 }), ...PV.tap(1.6, UI.more, { move: 0.7 }), ...PV.tap(2.9, UI.pick("Against"), { move: 0.6 }), ...PV.tap(4.1, UI.opt("Absent"), { move: 0.6, ring: false }),
    [5.3, { do: "move", to: within(COMP, "button", /^Run as/), dur: 0.8 }], [5.8, { do: "ring", sel: within(COMP, "button", /^Run as/), dur: 1.4 }],
  ],
});

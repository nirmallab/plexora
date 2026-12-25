// Adjusted for Side: refused, and why. Narration h04 h05. State C1
PV.story({
  duration: 18.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 18.8, { from: -1 }),
  screenPoses: { FORM: [950, 350, 1.55], MSG: [950, 380, 1.6] }, screenCam: [[0, "FORM"], [7.0, "FORM"], [8.2, "MSG"], [18.8, "MSG"]],
  voice: [[0.4, "h04"], [7.4, "h05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 156)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1530, 520], dur: 0.05 }],
    ...PV.tap(0.3, UI.gear, { move: 0.6 }), ...PV.tap(1.5, UI.more, { move: 0.6 }), ...PV.tap(2.7, UI.pick("Adjusted for"), { move: 0.6 }), ...PV.tap(4.0, UI.opt("Side"), { move: 0.6, ring: false }),
    ...PV.tap(5.3, within(COMP, "button", /^Run as/), { move: 0.7 }),
    [6.8, { do: "wait", until: () => /cannot be used/.test(step(COMP)().innerText), label: "refused", max: 120 }],
    [7.2, { do: "move", to: [1240, 820], dur: 1.0 }],
  ],
});

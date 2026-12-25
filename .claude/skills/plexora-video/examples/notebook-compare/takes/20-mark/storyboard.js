// Markers: one more Compare groups, of the markers. Narration d01. State C1
PV.story({
  duration: 12.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 12.2),
  screenPoses: { TOOL: [487, 806, 1.97], FORM: [950, 330, 1.65], RUN: [1010, 330, 1.7] },
  screenCam: [[0, "TOOL"], [2.6, "TOOL"], [3.7, "FORM"], [12.2, "FORM"]],
  voice: [[0.5, "d01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)], [2.8, scrollTo(step(COMP), 140)]], 0.9),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(0.9, UI.tool("compare"), { move: 0.9 }),
    [2.9, { do: "wait", until: drive(() => !!within(COMP, "button", /^Confirm$/)(), ...mmr), label: "step added", max: 60 }],
    ...PV.tap(4.0, within(COMP, "button", /^Marker expression$/), { move: 0.8 }),
    [6.4, { do: "ring", sel: UI.row(COMP, "Markers"), dur: 2.4, focus: false }],
    ...PV.tap(8.4, within(COMP, "button", /^Confirm$/), { move: 0.8 }), ...PV.tap(10.2, within(COMP, "button", /^Compare groups$/), { move: 0.8 }),
  ],
});

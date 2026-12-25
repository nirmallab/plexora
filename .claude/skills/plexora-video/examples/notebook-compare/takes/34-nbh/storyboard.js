// Neighborhoods: composition again, with other labels. Narration e05. State C3
PV.story({
  duration: 11.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 11.2, { from: -1 }),
  screenPoses: { TOOL: [487, 806, 1.97], FORM: [950, 330, 1.65], RUN: [1010, 330, 1.7] },
  screenCam: [[0, "TOOL"], [2.2, "TOOL"], [3.3, "FORM"], [11.2, "FORM"]],
  voice: [[0.5, "e05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)], [2.4, scrollTo(step(COMP), 140)]], 0.9),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(0.5, UI.tool("compare"), { move: 0.9 }),
    [2.5, { do: "wait", until: drive(() => !!within(COMP, "button", /^Confirm$/)(), ...mmr), label: "step added", max: 60 }],
    [3.2, { do: "ring", sel: UI.row(COMP, "What"), dur: 2.0, focus: false }], [3.0, { do: "move", to: [1240, 480], dur: 0.8 }],
    ...PV.tap(5.0, UI.pick("Labels"), { move: 0.7 }), ...PV.tap(6.6, UI.opt("neighborhoods_r92_n8_named"), { move: 0.6, ring: false }),
    ...PV.tap(8.1, within(COMP, "button", /^Confirm$/), { move: 0.7 }), ...PV.tap(9.6, within(COMP, "button", /^Compare groups$/), { move: 0.7 }),
  ],
});

// A spatial result: the distances, against chance. Narration e01. State C2
PV.story({
  duration: 11.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 11.0),
  screenPoses: { TOOL: [487, 806, 1.97], FORM: [950, 330, 1.65], RUN: [1010, 330, 1.7] },
  screenCam: [[0, "TOOL"], [2.2, "TOOL"], [3.3, "FORM"], [11.0, "FORM"]],
  voice: [[0.5, "e01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)], [2.4, scrollTo(step(COMP), 140)]], 0.9),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(0.5, UI.tool("compare"), { move: 0.9 }),
    [2.5, { do: "wait", until: drive(() => !!within(COMP, "button", /^Confirm$/)(), ...mmr), label: "step added", max: 60 }],
    ...PV.tap(3.0, within(COMP, "button", /^A spatial result$/), { move: 0.7 }),
    ...PV.tap(4.7, UI.pick("Spatial step"), { move: 0.6 }), ...PV.tap(6.0, UI.opt("distance_s20"), { move: 0.6, ring: false }),
    [7.2, { do: "ring", sel: UI.row(COMP, "Distance"), dur: 1.8, focus: false }],
    ...PV.tap(7.9, within(COMP, "button", /^Confirm$/), { move: 0.7 }), ...PV.tap(9.4, within(COMP, "button", /^Compare groups$/), { move: 0.7 }),
  ],
});

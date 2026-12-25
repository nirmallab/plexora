// Two groups: Compare groups is added, MMR, each patient once, against pMMR. Narration b01-b04. State N, every step folded
PV.story({
  duration: 36.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 36.0),
  screenPoses: { TOOL: [487, 806, 1.97], FORM: [950, 330, 1.65], RUN: [950, 370, 1.45] },
  screenCam: [[0, "TOOL"], [3.0, "TOOL"], [4.2, "FORM"], [27.0, "FORM"], [28.2, "RUN"], [36.0, "RUN"]],
  voice: [[0.5, "b01"], [9.4, "b02"], [14.4, "b03"], [27.5, "b04"]],
  tracks: scrollEl(UI.main, [[0, null], [3.4, scrollTo(step(COMP), 140)]], 1.0),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(1.0, UI.tool("compare"), { move: 1.1 }),
    [3.2, { do: "wait", until: () => !!within(COMP, "button", /^Confirm$/)(), label: "step added", max: 30 }],
    [3.9, { do: "move", to: [1240, 520], dur: 1.0 }],
    [5.0, { do: "ring", sel: UI.row(COMP, "What"), dur: 3.6, focus: false }],
    ...PV.tap(9.4, UI.pick("Compare"), { move: 0.9 }), ...PV.tap(11.1, UI.opt("MMR"), { move: 0.7, ring: false }),
    [13.0, { do: "move", to: [1240, 520], dur: 0.9 }], [14.6, { do: "ring", sel: UI.row(COMP, "Count each"), dur: 11.0, focus: false }],
    ...PV.tap(26.9, UI.more, { move: 0.8 }), ...PV.tap(28.7, UI.pick("Against"), { move: 0.7 }), ...PV.tap(30.4, UI.opt("pMMR"), { move: 0.6, ring: false }),
    ...PV.tap(32.0, within(COMP, "button", /^Confirm$/), { move: 0.8 }), ...PV.tap(33.8, within(COMP, "button", /^Compare groups$/), { move: 0.8 }),
  ],
});

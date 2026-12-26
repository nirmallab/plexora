// Compare groups on the named neighborhoods, by repair status, each patient once. Narration g01. State N3
TOOL = COMP;
const list = scrollEl(".sm-tools", [[0, 0], [0.05, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.6);
const page = scrollEl(UI.main, [[0, null], [4.7, scrollTo(step(COMP), 140)]], 0.8);
PV.story({
  duration: 16.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 16.8),
  screenPoses: { LIST: [487, 806, 1.97], FORM: [950, 340, 1.55] },
  screenCam: [[0, "LIST"], [4.6, "LIST"], [5.6, "FORM"], [16.8, "FORM"]],
  voice: [[0.5, "g01"]],
  tracks: (s) => { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(2.9, UI.tool("compare"), { move: 1.0 }),
    [4.5, { do: "wait", until: () => !!within(COMP, "button", /^Composition$/)(), label: "step added", max: 60 }],
    [5.6, { do: "ring", sel: UI.row(COMP, "What"), dur: 1.2, focus: false }],
    ...PV.tap(6.4, UI.pick("Labels"), { move: 0.6 }), ...PV.tap(7.7, UI.opt("neighborhoods_r92_n12_named"), { move: 0.5, ring: false }),
    ...PV.tap(9.2, UI.pick("Compare"), { move: 0.6 }), ...PV.tap(10.5, UI.opt("MMR"), { move: 0.5, ring: false }),
    [12.4, { do: "ring", sel: UI.row(COMP, "Count each"), dur: 1.6, focus: false }],
    ...PV.tap(13.7, within(COMP, "button", /^Confirm$/), { move: 0.8, ring: false }),
    ...PV.tap(15.1, within(COMP, "button", /^Compare groups$/), { move: 0.7, ring: false }),
  ],
});

// Compare groups on the polarization step, MMR, each patient once. Narration g01. State K0
TOOL = COMP;
const list = scrollEl(".sm-tools", [[0, 0], [0.05, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.6);
const page = scrollEl(UI.main, [[0, null], [3.4, scrollTo(step(COMP), 140)]], 0.7);
PV.story({
  duration: 14.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 14.4),
  screenPoses: { LIST: [487, 806, 1.97], FORM: [950, 340, 1.55] },
  screenCam: [[0, "LIST"], [3.3, "LIST"], [4.2, "FORM"], [14.4, "FORM"]],
  voice: [[0.5, "g01"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(1.7, UI.tool("compare"), { move: 0.9 }),
    [3.3, { do: "wait", until: () => !!within(COMP, "button", /^A spatial result$/)(), label: "step added", max: 30 }],
    ...PV.tap(4.4, within(COMP, "button", /^A spatial result$/), { move: 0.6 }),
    [5.5, { do: "wait", until: () => !!UI.row(COMP, "Spatial step")(), label: "the spatial steps", max: 30 }], [5.6, { do: "ring", sel: UI.row(COMP, "Spatial step"), dur: 1.0, focus: false }],
    ...PV.tap(6.4, UI.pick("Compare"), { move: 0.5 }), ...PV.tap(7.4, UI.opt("MMR"), { move: 0.4, ring: false }),
    [8.4, { do: "ring", sel: UI.row(COMP, "Count each"), dur: 1.5, focus: false }],
    ...PV.tap(9.9, within(COMP, "button", /^Confirm$/), { move: 0.7 }), ...PV.tap(11.9, within(COMP, "button", /^Compare groups$/), { move: 0.8 }),
  ],
});

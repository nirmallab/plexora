// Compare groups on the interaction step, MMR, each patient once. Narration g01. State J1
TOOL = COMP;
const list = scrollEl(".sm-tools", [[0, 0], [0.05, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.6);
const page = scrollEl(UI.main, [[0, null], [4.9, scrollTo(step(COMP), 140)]], 0.9);
PV.story({
  duration: 17.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 17.4),
  screenPoses: { LIST: [487, 806, 1.97], FORM: [950, 340, 1.55] },
  screenCam: [[0, "LIST"], [4.8, "LIST"], [5.8, "FORM"], [17.4, "FORM"]],
  voice: [[0.5, "g01"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(3.0, UI.tool("compare"), { move: 1.0 }),
    [4.8, { do: "wait", until: () => !!within(COMP, "button", /^A spatial result$/)(), label: "step added", max: 30 }],
    ...PV.tap(6.0, within(COMP, "button", /^A spatial result$/), { move: 0.7 }),
    [7.8, { do: "ring", sel: UI.row(COMP, "Spatial step"), dur: 1.4, focus: false }],
    ...PV.tap(8.8, UI.pick("Compare"), { move: 0.6 }), ...PV.tap(10.0, UI.opt("MMR"), { move: 0.5, ring: false }),
    [11.2, { do: "ring", sel: UI.row(COMP, "Count each"), dur: 1.4, focus: false }],
    ...PV.tap(12.8, within(COMP, "button", /^Confirm$/), { move: 0.8 }),
    ...PV.tap(14.9, within(COMP, "button", /^Compare groups$/), { move: 0.8 }),
  ],
});

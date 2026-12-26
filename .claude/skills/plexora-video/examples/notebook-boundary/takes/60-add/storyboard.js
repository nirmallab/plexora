// Compare groups on the edge, MMR, each patient once. Narration g01. State K1
TOOL = COMP;
const list = scrollEl(".sm-tools", [[0, 0], [0.05, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.6);
const page = scrollEl(UI.main, [[0, null], [4.6, scrollTo(step(COMP), 140)]], 0.6);
PV.story({
  duration: 15.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 15.6),
  screenPoses: { LIST: [487, 806, 1.97], FORM: [950, 340, 1.55] },
  screenCam: [[0, "LIST"], [4.5, "LIST"], [5.3, "FORM"], [15.6, "FORM"]],
  voice: [[0.5, "g01"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(3.0, UI.tool("compare"), { move: 0.8 }),
    [4.5, { do: "wait", until: () => !!within(COMP, "button", /^A spatial result$/)(), label: "step added", max: 30 }],
    ...PV.tap(5.4, within(COMP, "button", /^A spatial result$/), { move: 0.6 }),
    [6.6, { do: "wait", until: () => !!UI.row(COMP, "Spatial step")(), label: "the spatial steps", max: 30 }], [6.7, { do: "ring", sel: UI.row(COMP, "Spatial step"), dur: 1.4, focus: false }],
    ...PV.tap(8.1, UI.pick("Compare"), { move: 0.5 }), ...PV.tap(9.1, UI.opt("MMR"), { move: 0.4, ring: false }),
    [11.6, { do: "ring", sel: UI.row(COMP, "Count each"), dur: 1.4, focus: false }],
    ...PV.tap(12.2, within(COMP, "button", /^Confirm$/), { move: 0.5 }), ...PV.tap(14.0, within(COMP, "button", /^Compare groups$/), { move: 0.5 }),
  ],
});

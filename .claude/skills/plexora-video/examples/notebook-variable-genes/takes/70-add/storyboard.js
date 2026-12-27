// Compare groups on the scores, healthy against IBD, each patient once. Narration h01. State K1
TOOL = COMP;
const page = scrollEl(UI.main, [[0, null], [4.8, scrollTo(step(COMP), 140)]], 0.6);
PV.story({
  duration: 15.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(7, 15.6),
  screenPoses: { LIST: [487, 760, 1.97], FORM: [950, 340, 1.55] },
  screenCam: [[0, "LIST"], [4.7, "LIST"], [5.5, "FORM"], [15.6, "FORM"]],
  voice: [[0.5, "h01"]],
  tracks(s) { page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(3.4, UI.tool("compare"), { move: 0.8 }),
    [4.7, { do: "wait", until: () => !!within(COMP, "button", /^A spatial result$/)(), label: "step added", max: 30 }],
    ...PV.tap(5.6, within(COMP, "button", /^A spatial result$/), { move: 0.6 }),
    [6.7, { do: "wait", until: () => !!UI.row(COMP, "Spatial step")(), label: "the spatial steps", max: 30 }],
    ...PV.tap(7.2, UI.pick("Compare"), { move: 0.5 }), ...PV.tap(8.3, UI.opt("Group"), { move: 0.4, ring: false }),
    ...PV.tap(10.6, UI.pick("Count each"), { move: 0.7 }), ...PV.tap(11.7, UI.opt("patient"), { move: 0.4, ring: false }),
    ...PV.tap(13.0, within(COMP, "button", /^Confirm$/), { move: 0.5, ring: false }), ...PV.tap(14.3, within(COMP, "button", /^Compare groups$/), { move: 0.5 }),
  ],
});

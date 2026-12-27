// Compare groups on the markers, healthy against IBD, each patient once. Narration i01. State M
TOOL = COMP;
const page = scrollEl(UI.main, [[0, null], [3.4, scrollTo(step(COMP), 140)]], 0.6);
PV.story({
  duration: 17.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(8, 17.2),
  screenPoses: { LIST: [487, 760, 1.97], FORM: [950, 340, 1.55] },
  screenCam: [[0, "LIST"], [3.2, "LIST"], [4.0, "FORM"], [17.2, "FORM"]],
  voice: [[0.4, "i01"]],
  tracks(s) { page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...hit(2.9, UI.tool("compare"), { move: 0.8 }), [3.3, { do: "wait", until: () => !!within(COMP, "button", /^A spatial result$/)(), label: "step added", max: 30 }],
    ...hit(5.4, within(COMP, "button", /^A spatial result$/), { move: 0.6 }), [6.2, { do: "wait", until: () => !!UI.row(COMP, "Spatial step")(), label: "the steps", max: 30 }], [6.4, { do: "ring", sel: UI.row(COMP, "Spatial step"), dur: 1.6, focus: false }],
    ...hit(8.8, UI.pick("Compare"), { move: 0.5 }), ...hit(9.8, UI.opt("Group"), { move: 0.4, ring: false }),
    ...hit(13.0, UI.pick("Count each"), { move: 0.7 }), ...hit(13.9, UI.opt("patient"), { move: 0.4, ring: false }),
    ...hit(14.7, within(COMP, "button", /^Confirm$/), { move: 0.4, ring: false }), ...hit(16.4, within(COMP, "button", /^Compare groups$/), { move: 0.4 }),
  ],
});

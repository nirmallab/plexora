// Compare groups on the Hotspots step: what there is to compare, each patient once. Narration g01. State H1
TOOL = COMP;
const list = scrollEl(".sm-tools", [[0, 0], [0.05, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.6);
const page = scrollEl(UI.main, [[0, null], [3.6, scrollTo(step(COMP), 140)]], 0.7);
PV.story({
  duration: 17.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 17.0),
  screenPoses: { LIST: [487, 806, 1.97], FORM: [950, 340, 1.55] },
  screenCam: [[0, "LIST"], [3.5, "LIST"], [4.4, "FORM"], [17.0, "FORM"]],
  voice: [[0.5, "g01"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(2.0, UI.tool("compare"), { move: 0.9 }),
    [3.5, { do: "wait", until: () => !!within(COMP, "button", /^A spatial result$/)(), label: "step added", max: 30 }],
    ...PV.tap(4.4, within(COMP, "button", /^A spatial result$/), { move: 0.4 }),
    [5.4, { do: "wait", until: () => !!UI.pick("Spatial step")(), label: "the spatial steps", max: 30 }], ...PV.tap(5.5, UI.pick("Spatial step"), { move: 0.4 }),
    [6.8, { do: "ring", sel: UI.opt("hotspots"), dur: 1.8, focus: false }], [8.7, { do: "ring", sel: UI.opt("hotspots: shared hotspots"), dur: 1.5, focus: false }], [10.3, { do: "ring", sel: UI.opt("hotspots: shared, against chance"), dur: 1.9, focus: false }],
    ...PV.tap(12.0, UI.opt("hotspots"), { move: 0.4, ring: false }), [13.0, { do: "ring", sel: UI.row(COMP, "Count each"), dur: 1.5, focus: false }],
    ...PV.tap(14.2, within(COMP, "button", /^Confirm$/), { move: 0.5 }), ...PV.tap(15.5, within(COMP, "button", /^Compare groups$/), { move: 0.6 }),
  ],
});

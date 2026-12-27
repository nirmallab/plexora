// Compare groups on the patches against chance: repair status, each patient once. Narration g01. State P2
TOOL = COMP;
const list = scrollEl(".sm-tools", [[0, 0], [0.05, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.6);
const page = scrollEl(UI.main, [[0, null], [4.0, scrollTo(step(COMP), 140)]], 0.7);
PV.story({
  duration: 22.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 22.2),
  screenPoses: { LIST: [487, 806, 1.97], FORM: [950, 340, 1.55], LOW: [950, 400, 1.4] },
  screenCam: [[0, "LIST"], [3.9, "LIST"], [4.8, "FORM"], [15.3, "FORM"], [16.2, "LOW"], [22.2, "LOW"]],
  voice: [[0.5, "g01"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(2.4, UI.tool("compare"), { move: 0.9 }),
    [3.9, { do: "wait", until: () => !!within(COMP, "button", /^A spatial result$/)(), label: "step added", max: 30 }],
    ...PV.tap(4.8, within(COMP, "button", /^A spatial result$/), { move: 0.4 }),
    [5.9, { do: "wait", until: () => !!UI.pick("Spatial step")(), label: "the spatial steps", max: 30 }], ...PV.tap(6.0, UI.pick("Spatial step"), { move: 0.4 }),
    [8.1, { do: "ring", sel: spatial(/_[0-9a-z]+$/), dur: 1.7, focus: false }], [10.2, { do: "ring", sel: spatial(/against chance$/), dur: 2.0, focus: false }],
    ...PV.tap(12.3, spatial(/against chance$/), { move: 0.4, ring: false }),
    ...PV.tap(13.4, UI.pick("Compare"), { move: 0.4 }), ...PV.tap(14.4, UI.opt("MMR"), { move: 0.4, ring: false }),
    ...PV.tap(15.5, UI.more, { move: 0.5 }), [16.5, { do: "wait", until: () => !!UI.pick("Against")(), label: "more settings", max: 30 }], ...PV.tap(16.5, UI.pick("Against"), { move: 0.4 }), ...PV.tap(17.4, UI.opt("pMMR"), { move: 0.4, ring: false }),
    [18.1, { do: "ring", sel: UI.row(COMP, "Count each"), dur: 1.2, focus: false }],
    ...PV.tap(18.9, within(COMP, "button", /^Confirm$/), { move: 0.6 }), ...PV.tap(20.3, within(COMP, "button", /^Compare groups$/), { move: 0.6 }),
  ],
});

// Compare groups on the composition: repair status, each patient once. Narration g01. State P2
TOOL = COMP;
const list = scrollEl(".sm-tools", [[0, 0], [0.05, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.6);
const page = scrollEl(UI.main, [[0, null], [4.4, scrollTo(step(COMP), 140)]], 0.7);
PV.story({
  duration: 14.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 14.8),
  screenPoses: { LIST: [487, 806, 1.97], FORM: [950, 340, 1.55] },
  screenCam: [[0, "LIST"], [4.2, "LIST"], [5.1, "FORM"], [14.8, "FORM"]],
  voice: [[0.5, "g01"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...tapAt(3.8, UI.tool("compare"), { move: 0.9 }),
    [4.1, { do: "wait", until: () => !!within(COMP, "button", /^Composition$/)(), label: "step added", max: 30 }],
    [5.4, { do: "ring", sel: within(COMP, "button", /^Composition$/), dur: 1.2, focus: false }],
    ...tapAt(7.1, UI.pick("Compare"), { move: 0.4 }), ...tapAt(8.1, UI.opt("MMR"), { move: 0.4, ring: false }),
    [9.0, { do: "ring", sel: UI.row(COMP, "Count each"), dur: 1.7, focus: false }],
    ...tapAt(11.7, within(COMP, "button", /^Confirm$/), { move: 0.7 }), ...tapAt(13.1, within(COMP, "button", /^Compare groups$/), { move: 0.6 }),
  ],
});

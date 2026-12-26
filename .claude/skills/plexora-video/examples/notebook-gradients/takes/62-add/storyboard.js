// Compare groups on this step, MMR, one trend named first. Narration g02. State G1
TOOL = COMP;
const list = scrollEl(".sm-tools", [[0, 0], [0.05, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.6);
const page = scrollEl(UI.main, [[0, null], [2.3, scrollTo(step(COMP), 140)]], 0.7);
PV.story({
  duration: 15.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 15.4, { from: -1 }),
  screenPoses: { LIST: [487, 806, 1.97], FORM: [925, 395, 1.66] },
  screenCam: [[0, "LIST"], [2.2, "LIST"], [3.1, "FORM"], [15.4, "FORM"]],
  voice: [[0.5, "g02"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(0.8, UI.tool("compare"), { move: 0.8 }), [2.2, { do: "wait", until: () => !!within(COMP, "button", /^A spatial result$/)(), label: "step added", max: 60 }],
    ...PV.tap(3.0, within(COMP, "button", /^A spatial result$/), { move: 0.5 }), [3.9, { do: "wait", until: () => !!UI.row(COMP, "Spatial step")(), label: "the spatial steps", max: 60 }], [4.0, { do: "ring", sel: UI.row(COMP, "Spatial step"), dur: 0.9, focus: false }],
    ...PV.tap(4.9, UI.pick("Compare"), { move: 0.5 }), ...PV.tap(5.9, UI.opt("MMR"), { move: 0.4, ring: false }),
    ...PV.tap(7.0, within(COMP, "button", /^Confirm$/), { move: 0.6 }),
    [8.4, { do: "wait", until: () => !!UI.pickIn("Values")(), label: "the values", max: 60 }], ...PV.tap(8.6, UI.pickIn("Values"), { move: 0.6 }),
    [9.9, { do: "type", text: "PD-L1 in" }], ...PV.tap(11.0, UI.choice("PD-L1 in Macrophage"), { move: 0.5, ring: false }), ...PV.tap(12.0, vis(".sm-ui-picker .sm-ui-pop-x"), { move: 0.4, ring: false }),
    ...PV.tap(13.6, within(COMP, "button", /^Compare groups$/), { move: 0.8 }),
  ],
});

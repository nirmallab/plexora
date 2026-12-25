// Compare groups: the two groups, each patient once, confirmed. Narration h01 h02. State N2, every step folded
const done = () => { const g = UI.plot(COMP)(); return !!g?.querySelector(".main-svg") && !!within(COMP, "button", /^Rerun$/)(); };
PV.story({
  duration: 21.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 21.0),
  screenPoses: { TOOL: [487, 806, 1.97], FORM: [940, 480, 1.6], TOP: [940, 490, 1.65] },
  screenCam: [[0, "TOOL"], [5.8, "TOOL"], [7.0, "FORM"], [21.0, "TOP"]],
  voice: [[0.4, "h01"], [6.6, "h02"]],
  tracks: scrollEl(UI.main, [[0, null], [6.0, scrollTo(step(COMP), 260)]], 1.0),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [900, 700], dur: 0.05 }],
    ...PV.tap(3.6, UI.tool("compare"), { move: 1.1 }),
    [5.6, { do: "wait", until: () => !!within(COMP, "button", /^Confirm$/)(), label: "step added", max: 30 }],
    [6.9, { do: "ring", sel: UI.row(COMP, "Compare"), dur: 1.4, focus: false }],
    [8.0, { do: "move", to: within(COMP, "button", /^imageid$/), dur: 0.8 }], [8.4, { do: "ring", sel: UI.row(COMP, "Count each"), dur: 3.0, focus: false }], [9.2, { do: "click" }],
    ...PV.tap(9.7, UI.opt("patient"), { move: 0.7, ring: false }),
    [11.4, { do: "move", to: [1240, 480], dur: 0.8 }],
    [15.6, { do: "ring", sel: () => within(COMP, "button", /^Confirm$/)()?.parentElement, dur: 2.2, focus: false }],
    ...PV.tap(16.9, within(COMP, "button", /^Confirm$/), { move: 0.8, ring: false }),
    ...PV.tap(18.9, within(COMP, "button", /^Compare groups$/), { move: 0.9 }),
  ],
});

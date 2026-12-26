// Cell-cell interaction: what counts as a neighbor, how far, and the settings that matter, run. Narration b01-b04. State A
const done = () => { const g = UI.plot(INTER)(); return !!g?.querySelector(".main-svg") && !!within(INTER, "button", /^Rerun$/)(); };
PV.story({
  duration: 51.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 51.0),
  screenPoses: { LIST: [487, 760, 1.97], FORM: [950, 340, 1.6], MORE: [950, 430, 1.6], RES: [950, 380, 1.45] },
  screenCam: [[0, "LIST"], [2.6, "LIST"], [3.7, "FORM"], [35.4, "FORM"], [36.6, "MORE"], [48.6, "MORE"], [48.7, "RES"], [51.0, "RES"]],
  voice: [[0.5, "b01"], [6.0, "b02"], [21.2, "b03"], [35.0, "b04"]],
  tracks: scrollEl(UI.main, [[0, null], [2.7, scrollTo(step(INTER), 140)], [48.62, scrollTo(step(INTER), 110)]], [1.0, 0.03]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(0.8, UI.tool("interaction"), { move: 1.0 }),
    [2.5, { do: "wait", until: () => !!UI.number(INTER, "Radius")(), label: "step added", max: 30 }],
    [3.9, { do: "ring", sel: UI.row(INTER, "Cell labels"), dur: 1.8, focus: false }],
    [7.4, { do: "ring", sel: UI.row(INTER, "Neighbors"), dur: 2.4, focus: false }],
    ...PV.tap(10.4, within(INTER, "button", /^Nearest cells$/), { move: 0.9 }),
    ...PV.tap(18.4, within(INTER, "button", /^Within a radius$/), { move: 0.8 }),
    [21.6, { do: "ring", sel: UI.row(INTER, "Radius"), dur: 8.0, focus: false }],
    [30.4, { do: "move", to: UI.number(INTER, "Radius"), dur: 0.9 }], [31.5, { do: "click" }],
    [31.7, { do: "call", fn: setField(UI.number(INTER, "Radius")) }], [32.0, { do: "type", text: "92", cps: 5 }],
    [32.8, { do: "ring", sel: UI.row(INTER, "Radius"), dur: 1.8, focus: false }],
    ...PV.tap(35.0, () => within(INTER, "button", /^More settings/)(), { move: 0.9 }),
    [36.8, { do: "ring", sel: UI.row(INTER, "Permutations"), dur: 2.8, focus: false }],
    ...PV.tap(40.0, UI.pick("Count each"), { move: 0.8 }), ...PV.tap(41.7, UI.opt("patient"), { move: 0.6, ring: false }),
    [43.4, { do: "ring", sel: UI.row(INTER, "Count each"), dur: 2.6, focus: false }],
    ...PV.tap(46.4, within(INTER, "button", /^Run cell/), { move: 1.0 }),
    [48.6, { do: "wait", until: done, label: "interaction", max: 300 }],
  ],
});

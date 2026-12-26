// Boundaries: the region, who to count, how thick the edge is, run. Narration c01 c02 c03. State K0
const done = () => { const g = UI.plot(EDGE)(); return !!g?.querySelector(".main-svg") && !!within(EDGE, "button", /^Rerun$/)(); };
const list = scrollEl(".sm-tools", [[0, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]]);
const page = scrollEl(UI.main, [[0, null], [3.5, scrollTo(step(EDGE), 140)], [31.62, scrollTo(step(EDGE), 110)]], [0.8, 0.03]);
PV.story({
  duration: 35.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 35.4),
  screenPoses: { LIST: [487, 760, 1.97], LIB: [960, 540, 1.12], FORM: [950, 340, 1.6], MORE: [950, 420, 1.6], RES: [950, 400, 1.45] },
  screenCam: [[0, "LIST"], [1.4, "LIST"], [2.2, "LIB"], [3.4, "LIB"], [4.4, "FORM"], [13.6, "FORM"], [14.6, "MORE"], [31.6, "MORE"], [31.7, "RES"], [35.4, "RES"]],
  voice: [[0.5, "c01"], [13.6, "c02"], [29.4, "c03"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(0.4, vis(".sm-tools button, .sm-tools a, .sm-tools [role=button]", /^Advanced analysis/), { move: 0.8 }),
    ...PV.tap(2.2, vis('button[aria-label="Add Boundaries"]'), { move: 0.7 }),
    [3.3, { do: "wait", until: () => !!UI.row(EDGE, "Edge of")(), label: "step added", max: 30 }],
    [3.8, { do: "ring", sel: UI.row(EDGE, "Regions"), dur: 1.9, focus: false }],
    ...PV.tap(6.2, UI.pick("Edge of"), { move: 0.6 }), ...PV.tap(8.6, UI.opt("Epithelial"), { move: 0.7, ring: false }),
    [11.0, { do: "ring", sel: UI.row(EDGE, "Cell labels"), dur: 2.0, focus: false }],
    ...PV.tap(13.6, () => within(EDGE, "button", /^More settings/)(), { move: 0.7 }),
    ...PV.tap(18.8, UI.number(EDGE, "Radius"), { move: 0.6 }), [19.8, { do: "call", fn: setField(UI.number(EDGE, "Radius")) }], [20.0, { do: "type", text: "60", cps: 5 }],
    [17.3, { do: "ring", sel: UI.row(EDGE, "Radius"), dur: 3.8, focus: false }], [21.6, { do: "ring", sel: UI.row(EDGE, "Foreign neighbors"), dur: 6.6, focus: false }],
    ...PV.tap(29.0, within(EDGE, "button", /^Analyze boundaries$/), { move: 0.9 }),
    [31.6, { do: "wait", until: done, label: "the edge", max: 400 }],
  ],
});

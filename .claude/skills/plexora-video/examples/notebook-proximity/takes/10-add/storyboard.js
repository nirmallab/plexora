// Proximity score: where it is, the labels, three cell types, the radius, run. Narration b01 b02. State A
const done = () => !!UI.plot(PROX)()?._fullLayout && !/Drawing|Reading/.test(step(PROX)().innerText) && !!within(PROX, "button", /^Rerun$/)();
const list = scrollEl(".sm-tools", [[0, 0], [0.1, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.8);
const page = scrollEl(UI.main, [[0, null], [5.6, scrollTo(step(PROX), 140)], [26.8, scrollTo(step(PROX), 110)]], [0.9, 0.03]);
const pick = (t, name) => PV.tap(t, UI.choice(name), { move: 0.5, ring: false });
PV.story({
  duration: 30.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 30.0),
  screenPoses: { LIST: [487, 760, 1.97], LIB: [960, 540, 1.12], CARD: [1160, 330, 1.7], FORM: [950, 360, 1.55], RES: [950, 400, 1.45] },
  screenCam: [[0, "LIST"], [2.4, "LIST"], [3.2, "LIB"], [3.5, "LIB"], [4.2, "CARD"], [5.3, "CARD"], [6.3, "FORM"], [26.7, "FORM"], [26.9, "RES"], [30.0, "RES"]],
  voice: [[0.5, "b01"], [14.0, "b02"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(1.2, vis(".sm-tools button, .sm-tools a, .sm-tools [role=button]", /^Advanced analysis/), { move: 0.9 }),
    ...PV.tap(3.9, vis('button[aria-label="Add Proximity score"]'), { move: 0.9 }),
    [5.3, { do: "wait", until: () => !!step(PROX)() && !!pickIn(PROX, "Cell types")(), label: "step added", max: 60 }],
    [5.9, { do: "ring", sel: UI.row(PROX, "Cell labels"), dur: 1.4, focus: false }],
    ...PV.tap(7.3, pickIn(PROX, "Cell types"), { move: 0.7 }), ...pick(8.9, "CD8 T cell"), ...pick(10.0, "Macrophage"), ...pick(11.1, "Treg"), ...PV.tap(12.4, UI.close, { move: 0.5, ring: false }),
    ...PV.tap(14.4, UI.number(PROX, "Radius"), { move: 0.7 }), [15.6, { do: "call", fn: setField(UI.number(PROX, "Radius")) }], [15.8, { do: "type", text: "60", cps: 4 }],
    [16.8, { do: "move", to: [1340, 700], dur: 0.7 }], [17.6, { do: "ring", sel: UI.row(PROX, "Radius"), dur: 4.0, focus: false }],
    ...PV.tap(23.0, within(PROX, "button", /^Score proximity$/), { move: 0.9 }), [24.6, { do: "move", to: [1340, 900], dur: 0.8 }],
    [26.8, { do: "wait", until: done, label: "the score", max: 400 }],
  ],
});

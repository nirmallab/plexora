// Cell aggregates: where it is, the labels, the tumor held in place, purity, radius, smallest patch, run. Narration b02-b04. State P1
const done = () => !!UI.plot(AGG)()?._fullLayout && !/Drawing|Reading/.test(step(AGG)().innerText) && !!within(AGG, "button", /^Rerun$/)();
const list = scrollEl(".sm-tools", [[0, 0], [0.1, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.8);
const page = scrollEl(UI.main, [[0, null], [5.4, scrollTo(step(AGG), 140)], [35.6, scrollTo(step(AGG), 110)]], [0.9, 0.03]);
PV.story({
  duration: 38.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 38.0, { from: -1 }),
  screenPoses: { LIST: [487, 760, 1.97], LIB: [960, 540, 1.12], CARD: [1160, 330, 1.7], FORM: [950, 360, 1.55], RES: [950, 400, 1.45] },
  screenCam: [[0, "LIST"], [2.0, "LIST"], [2.8, "LIB"], [3.1, "LIB"], [3.8, "CARD"], [5.1, "CARD"], [6.1, "FORM"], [35.5, "FORM"], [35.7, "RES"], [38.0, "RES"]],
  voice: [[0.5, "b02"], [6.9, "b03"], [20.2, "b04"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(0.9, vis(".sm-tools button, .sm-tools a, .sm-tools [role=button]", /^Advanced analysis/), { move: 0.9 }),
    ...PV.tap(3.5, vis('button[aria-label="Add Cell aggregates"]'), { move: 0.9 }),
    [5.1, { do: "wait", until: () => !!step(AGG)() && !!pickIn(AGG, "Held in place")(), label: "step added", max: 60 }],
    [6.0, { do: "ring", sel: UI.row(AGG, "Cell labels"), dur: 1.5, focus: false }],
    ...PV.tap(7.6, pickIn(AGG, "Held in place"), { move: 0.7 }), ...PV.tap(9.6, UI.choice("Epithelial"), { move: 0.5, ring: false }), ...PV.tap(11.2, UI.close, { move: 0.5, ring: false }),
    [12.6, { do: "ring", sel: UI.row(AGG, "Held in place"), dur: 5.6, focus: false }],
    ...PV.tap(20.4, UI.number(AGG, "Purity"), { move: 0.7 }), [21.6, { do: "call", fn: setField(UI.number(AGG, "Purity")) }], [23.6, { do: "type", text: "50", cps: 4 }],
    ...PV.tap(25.0, UI.number(AGG, "Radius"), { move: 0.6 }), [26.1, { do: "call", fn: setField(UI.number(AGG, "Radius")) }], [28.2, { do: "type", text: "60", cps: 4 }],
    [29.2, { do: "move", to: [1340, 700], dur: 0.7 }], [31.0, { do: "ring", sel: UI.row(AGG, "Smallest patch"), dur: 2.0, focus: false }],
    ...PV.tap(32.7, within(AGG, "button", /^Find aggregates$/), { move: 0.7 }), [34.2, { do: "move", to: [1340, 900], dur: 0.8 }],
    [35.6, { do: "wait", until: done, label: "the patches", max: 600 }],
  ],
});

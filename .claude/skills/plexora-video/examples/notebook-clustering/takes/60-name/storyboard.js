// Name groups: the suggestions accepted, cluster 7 looked at on the tissue and named by hand. Narration f01-f03. State C10
const chip = (m) => () => { const row = document.querySelector(UI.eye(7)).closest("tr, .sm-annot-row, [role=row]"); return [...row.querySelectorAll("*")].filter((e) => e.textContent.trim() === m).pop(); };
PV.story({
  duration: 32.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 32.4),
  screenPoses: { ON: [800, 560, 1.35], LIST: [950, 742, 1.6], FIRST: [950, 650, 1.75], ROW: [950, 500, 1.75], TIS: [860, 690, 2.0] },
  screenCam: [[0, "F"], [0.8, "F"], [1.6, "ON"], [3.4, "ON"], [4.4, "LIST"], [8.6, "LIST"], [9.6, "FIRST"], [15.0, "FIRST"], [16.2, "TIS"], [18.4, "TIS"], [19.4, "ROW"], [32.4, "ROW"]],
  voice: [[0.5, "f01"], [8.4, "f02"], [18.2, "f03"]],
  tracks: scrollEl(UI.main, [[3.4, null], [3.45, () => document.querySelector(UI.main).scrollHeight], [16.2, scrollTo(UI.eye(7), 400)]]),
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(1.0, UI.tool("name_groups"), { move: 0.8 }),
    [3.3, { do: "wait", until: () => !!document.querySelector(UI.eye(7)) && !!within(NAME, "button", /^Accept suggestions$/)(), label: "step added", max: 60 }],
    ...PV.tap(4.3, within(NAME, "button", /^Accept suggestions$/), { move: 0.9 }),
    [10.4, { do: "ring", sel: () => UI.nameBox(7)(), dur: 3.6, focus: false }], [10.2, { do: "move", to: beside(UI.nameBox(7), 40, 8), dur: 0.9 }],
    ...PV.tap(14.2, UI.eye(7), { move: 0.8 }),
    [16.1, { do: "wait", until: () => { const c = [...step(NAME)().querySelectorAll("canvas")].find((e) => e.offsetParent && e.getBoundingClientRect().width > 300); return !!c; }, label: "tissue preview", max: 60 }],
    [15.5, { do: "move", to: [1505, 640], dur: 0.9 }],
    [19.0, { do: "ring", sel: chip("Ecad"), dur: 2.6, focus: false }],
    [21.4, { do: "ring", sel: chip("MART1"), dur: 5.2, focus: false }],
    ...PV.tap(27.0, UI.nameBox(7), { move: 0.8, ring: false }),
    [28.3, { do: "key", key: "Meta+A" }],
    [28.5, { do: "type", text: "Melanocytic cell", cps: 14 }],
    [30.3, { do: "key", key: "Enter" }],
  ],
});

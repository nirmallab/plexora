// Cell polarization: where it is, what it reads, the settings that matter, run. Narration b01-b05. State A
const done = () => { const g = UI.plot(POLAR)(); return !!g?.querySelector(".main-svg") && !!within(POLAR, "button", /^Rerun$/)(); };
const list = scrollEl(".sm-tools", [[0, 0], [0.6, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.9);
const page = scrollEl(UI.main, [[0, null], [7.7, scrollTo(step(POLAR), 140)], [60.42, scrollTo(step(POLAR), 110)]], [1.0, 0.03]);
PV.story({
  duration: 64.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 64.6),
  screenPoses: { LIST: [487, 760, 1.97], LIB: [960, 540, 1.12], CARD: [1160, 620, 1.7], FORM: [950, 340, 1.6], MORE: [950, 470, 1.6], RES: [950, 380, 1.45] },
  screenCam: [[0, "LIST"], [3.4, "LIST"], [4.4, "LIB"], [4.9, "LIB"], [5.9, "CARD"], [7.4, "CARD"], [8.4, "FORM"], [27.2, "FORM"], [28.4, "MORE"], [60.4, "MORE"], [60.5, "RES"], [64.6, "RES"]],
  voice: [[0.5, "b01"], [15.6, "b02"], [27.1, "b03"], [39.1, "b04"], [50.2, "b05"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(1.9, vis(".sm-tools button, .sm-tools a, .sm-tools [role=button]", /^Advanced analysis/), { move: 1.0 }),
    ...PV.tap(5.2, vis('button[aria-label="Add Cell polarization"]'), { move: 1.2 }),
    [7.4, { do: "wait", until: () => !!UI.row(POLAR, "Markers")(), label: "step added", max: 30 }], [7.6, { do: "move", to: [1190, 700], dur: 0.8 }],
    [16.2, { do: "ring", sel: UI.row(POLAR, "Markers"), dur: 4.8, focus: false }], [21.6, { do: "ring", sel: UI.row(POLAR, "Cell labels"), dur: 4.4, focus: false }],
    ...PV.tap(26.5, () => within(POLAR, "button", /^More settings/)(), { move: 0.9 }),
    [28.8, { do: "ring", sel: UI.row(POLAR, "Toward"), dur: 5.6, focus: false }], [35.0, { do: "ring", sel: UI.row(POLAR, "Use gates"), dur: 3.6, focus: false }],
    [39.4, { do: "ring", sel: UI.row(POLAR, "Neighbors"), dur: 2.2, focus: false }], [41.8, { do: "ring", sel: UI.row(POLAR, "Radius"), dur: 3.8, focus: false }],
    [45.8, { do: "move", to: within(POLAR, "button", /^Touching$/), dur: 0.8 }], [46.6, { do: "ring", sel: UI.row(POLAR, "Neighbors"), dur: 2.6, focus: false }],
    [50.6, { do: "ring", sel: UI.row(POLAR, "Fewest cells"), dur: 3.2, focus: false }], [54.2, { do: "ring", sel: UI.row(POLAR, "Measure"), dur: 4.4, focus: false }],
    ...PV.tap(58.4, within(POLAR, "button", /^Measure polarization$/), { move: 1.0 }),
    [60.4, { do: "wait", until: done, label: "polarization", max: 400 }],
  ],
});

// Spatial distance is added and run. Narration c01 c02. State A, every step folded
const done = () => { const g = UI.plot(DIST)(); return !!g?.querySelector(".main-svg") && !!within(DIST, "button", /^Rerun$/)(); };
PV.story({
  duration: 21.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 21.6),
  screenPoses: { STEPS: [800, 330, 1.45], TYPES: [830, 430, 1.75], TOOL: [640, 640, 1.45], FORM: [940, 560, 1.6], RES: [830, 480, 1.35] },
  screenCam: [[0, "F"], [0.9, "F"], [2.4, "STEPS"], [5.6, "STEPS"], [6.8, "TYPES"], [10.0, "TYPES"], [11.2, "TOOL"], [13.4, "TOOL"], [14.6, "FORM"], [19.6, "FORM"], [19.7, "RES"], [21.6, "RES"]],
  voice: [[0.5, "c01"], [14.1, "c02"]],
  tracks: scrollEl(UI.main, [[0, null], [13.6, scrollTo(step(DIST), 330)], [19.62, scrollTo(step(DIST), 110)]], [1.0, 0.03]),
  cues: [
    [0.2, { do: "cursor", show: true }], [0.2, { do: "move", to: [1180, 700], dur: 0.05 }],
    [7.3, { do: "ring", sel: step("Cell types from gates"), dur: 3.0, focus: false }],
    ...PV.tap(11.0, UI.tool("distance"), { move: 1.1 }),
    [13.2, { do: "wait", until: () => !!within(DIST, "button", /^Measure distances$/)(), label: "step added", max: 30 }],
    [15.6, { do: "ring", sel: UI.row(DIST, "Cell labels"), dur: 2.4, focus: false }],
    [15.4, { do: "move", to: [1180, 640], dur: 1.0 }],
    ...PV.tap(18.0, within(DIST, "button", /^Measure distances$/), { move: 0.9 }),
    [19.6, { do: "wait", until: done, label: "distances", max: 300 }],
  ],
});

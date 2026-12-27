// Cells per mm², run on film. Narration e02. State R2
const done = () => /Cells per mm²/.test(step(COMPO)().innerText) && !!UI.plot(COMPO)()?._fullLayout && !!right(UI.plot(COMPO))()?._fullLayout && !/Drawing|Reading/.test(step(COMPO)().innerText) && !!within(COMPO, "button", /^Rerun$/)();
PV.story({
  duration: 17.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 17.6, { from: -1 }),
  screenPoses: { TOP: [950, 340, 1.55], LEFT: [790, 439, 1.55] },
  screenCam: [[0, "TOP"], [9.0, "TOP"], [9.2, "LEFT"], [17.6, "LEFT"]],
  voice: [[0.5, "e02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMPO), 140)], [9.0, scrollTo(step(COMPO), 110)]], 0.03),
  cues: [
    sidebar, [0.03, { do: "wait", until: drawn(), label: "the step", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    ...PV.tap(3.7, UI.gear, { move: 0.7 }), [5.0, { do: "wait", until: () => !!within(COMPO, "button", /^Per mm²$/)(), label: "the settings", max: 60 }],
    ...PV.tap(5.6, within(COMPO, "button", /^Per mm²$/), { move: 0.6 }),
    ...PV.tap(7.2, within(COMPO, "button", /^Run as v3$/), { move: 0.7, ring: false }), [8.4, { do: "move", to: [1520, 980], dur: 0.4 }],
    [8.95, { do: "wait", until: done, label: "the counts", max: 400 }],
    [9.8, { do: "ring", sel: UI.zone("all", -0.4, 0, 1.25, 1), dur: 1.8, focus: false }], [11.8, { do: "ring", sel: UI.line(COMPO, "CD8 T cell"), dur: 1.5, focus: false }],
    [15.3, { do: "ring", sel: UI.line(COMPO, "Treg"), dur: 1.9, focus: false }], [15.5, { do: "ring", sel: UI.line(COMPO, "CD4 T cell"), dur: 1.7, focus: false }],
  ],
});

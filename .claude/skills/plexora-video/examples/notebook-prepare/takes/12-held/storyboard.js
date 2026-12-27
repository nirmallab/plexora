// What the cells held before, a box a person; the dashed line; the log layer. Narration b02 b03 b04. State A
const ready = drive(() => !!UI.view("Counts per ?cell")(), pressed(UI.view("Counts per ?cell")), () => !!UI.plot(NORM)()?._fullLayout?.yaxis && /before scaling/.test(step(NORM)().innerText));
PV.story({
  duration: 36.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 36.6, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.45], PLOT: [900, 400, 1.75], SAID: [950, 620, 1.55], TOP: [800, 330, 1.95], LIST: [487, 420, 1.97] },
  screenCam: [[0, "RES"], [2.4, "RES"], [3.6, "PLOT"], [20.2, "PLOT"], [21.2, "SAID"], [23.7, "SAID"], [24.6, "TOP"], [31.0, "TOP"], [32.4, "LIST"], [36.6, "LIST"]],
  voice: [[0.5, "b02"], [15.6, "b03"], [20.9, "b04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(NORM), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "the counts", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 880], dur: 0.05 }],
    [3.2, { do: "ring", sel: UI.data("one", -0.4, 0.4, 45, 480), dur: 1.4, focus: false }], [4.7, { do: "ring", sel: UI.data("mid", -0.4, 0.4, 160, 218), dur: 2.0, focus: false }],
    [7.5, { do: "ring", sel: UI.data("hi", 6.6, 7.4, 105, 780), dur: 3.0, focus: false }], [11.0, { do: "ring", sel: UI.data("lo", 5.6, 6.4, 31, 275), dur: 3.4, focus: false }],
    [16.0, { do: "ring", sel: UI.data("ten", -0.6, 8.6, 8000, 14000), dur: 4.0, focus: false }],
    [21.6, { do: "ring", sel: UI.text(NORM, /^Counts scaled to 10,000 per cell and logged, from X/), dur: 2.0, focus: false }], [24.6, { do: "ring", sel: UI.text(NORM, /^9 images, 458,981 cells .* the counts are kept as they were in X$/), dur: 2.6, focus: false }],
    [33.4, { do: "ring", sel: UI.tool("prepare"), dur: 3.0, focus: false }],
  ],
});

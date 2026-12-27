// The counts per cell again: far below the dashed line. Narration c05. State D
const ready = drive(() => !!UI.view("Counts per ?cell")(), pressed(UI.view("Counts per ?cell")), () => !!UI.plot(NORM)()?._fullLayout?.yaxis && /before scaling/.test(step(NORM)().innerText));
PV.story({
  duration: 12.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 12.2, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.45], PLOT: [900, 400, 1.75] },
  screenCam: [[0, "RES"], [2.0, "RES"], [3.2, "PLOT"], [12.2, "PLOT"]],
  voice: [[0.4, "c05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(NORM), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "the counts", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 880], dur: 0.05 }],
    [3.2, { do: "ring", sel: UI.data("held", -0.5, 8.5, 80, 380), dur: 2.3, focus: false }], [5.8, { do: "ring", sel: UI.data("ten", -0.6, 8.6, 8000, 14000), dur: 2.0, focus: false }],
    [8.0, { do: "ring", sel: UI.data("small", 5.6, 6.4, 31, 275), dur: 3.4, focus: false }],
  ],
});

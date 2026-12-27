// How many: the bars go flat; the first follows the counts. Narration c03 c04. State D
TOOL = PCAN;
const bars = () => !!UI.plot(PCAN)()?._fullLayout?.yaxis && /What each component explains/.test(step(PCAN)().innerText);
PV.story({
  duration: 34.9, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 34.9, { from: -1 }),
  screenPoses: { ALL: [1130, 420, 1.3], PLOT: [930, 400, 1.55], FIRST: [760, 460, 1.8], SAID: [950, 600, 1.5] },
  screenCam: [[0, "ALL"], [2.4, "ALL"], [3.5, "PLOT"], [19.2, "PLOT"], [20.4, "FIRST"], [25.6, "FIRST"], [26.8, "SAID"], [34.9, "SAID"]],
  voice: [[0.5, "c03"], [19.6, "c04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(PCAN), 110)]]),
  cues: [
    sidebar("How many"), [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...hit(1.7, UI.view("How many"), { move: 0.9 }), [2.2, { do: "wait", until: bars, label: "How many", max: 240 }], [2.5, { do: "move", to: [1240, 900], dur: 0.8 }],
    [4.0, { do: "ring", sel: UI.data("b2", 1.55, 2.45, 0, 2.9), dur: 2.6, focus: false }], [8.2, { do: "ring", sel: UI.data("flat", 7.5, 20.5, 0, 0.62), dur: 4.0, focus: false }],
    [20.4, { do: "ring", sel: UI.data("b1", 0.52, 1.48, 0, 4.52), dur: 4.6, focus: false }],
    [27.2, { do: "ring", sel: UI.text(PCAN, /^Component 1 follows the counts per cell: 0\.93/), dur: 5.0, focus: false }],
  ],
});

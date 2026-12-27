// Every image, the two of a patient joined. Narration f04. State M
TOOL = MIX;
PV.story({
  duration: 15.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 15.0, { from: -1 }),
  screenPoses: { ALL: [1270, 440, 1.45], TOP: [950, 370, 1.65] },
  screenCam: [[0, "TOP"], [0.4, "ALL"], [1.7, "ALL"], [2.6, "TOP"], [15.0, "TOP"]],
  voice: [[0.5, "f04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(MIX), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: result(MIX), label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 980], dur: 0.05 }],
    ...PV.tap(0.8, UI.view("Images"), { move: 0.6, ring: false }), [1.9, { do: "wait", until: drawn(/Share of cells/), label: "the images", max: 120 }], [2.2, { do: "move", to: [1560, 980], dur: 0.6 }],
    [4.0, { do: "ring", sel: UI.shares("one", 0.814, 0.814, 10.98, 12.72), dur: 2.4, focus: false }],
    [6.8, { do: "ring", sel: UI.shares("five", 0.79, 1.21, 2.9, 12.72), dur: 2.5, focus: false }],
    [9.8, { do: "ring", sel: UI.shares("near", 1.187, 1.187, 10.77, 11.17), dur: 2.3, focus: false }],
    [12.4, { do: "ring", sel: UI.shares("far", 0.907, 0.907, 4.88, 10.57), dur: 2.3, focus: false }],
  ],
});

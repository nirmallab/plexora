// The heatmap: which markers are shared; the table. Narration g01. State M
const row = () => [...step(GENES)().querySelectorAll(".sm-mk-row")].find((e) => /^CD74/.test(e.textContent.trim()));
PV.story({
  duration: 14.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 14.8),
  screenPoses: { ALL: [1130, 480, 1.3] },
  screenCam: [[0, "ALL"], [14.8, "ALL"]],
  voice: [[0.5, "g01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...hit(3.2, UI.view("Top markers: ?heatmap"), { move: 0.9 }), [4.0, { do: "wait", until: () => !!row(), label: "the heatmap", max: 240 }], [4.3, { do: "move", to: [1240, 900], dur: 0.7 }],
    [9.0, { do: "ring", sel: row, dur: 2.8, focus: false }],
    ...hit(12.6, UI.view("Table"), { move: 0.8 }), [13.2, { do: "wait", until: () => !!within(GENES, "table")(), label: "the table", max: 120 }],
  ],
});

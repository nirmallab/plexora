// Voronoi: a tile for each cell. Narration d04. State N1
PV.story({
  duration: 11.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 11.0, { from: -1 }),
  screenPoses: { ALL: [1150, 470, 1.25], MAP: [930, 430, 1.65] },
  screenCam: [[0, "ALL"], [2.4, "ALL"], [3.6, "MAP"], [11.0, "MAP"]],
  voice: [[0.6, "d04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(NICHE), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1525, 760], dur: 0.05 }],
    ...PV.tap(0.3, UI.view("Voronoi"), { move: 0.9 }),
    [2.2, { do: "wait", until: () => /Neighborhoods in CRC_01/.test(step(NICHE)().innerText), label: "the tiles", max: 120 }],
    [2.4, { do: "move", to: [1525, 940], dur: 0.9 }],
  ],
});

// Marker heatmap, and what a high marker may mean. Narration c06. State N1
PV.story({
  duration: 10.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 10.4, { from: -1 }),
  screenPoses: { ALL: [1178, 430, 1.3], MAP: [930, 400, 1.7] },
  screenCam: [[0, "ALL"], [2.4, "ALL"], [3.6, "MAP"], [10.4, "MAP"]],
  voice: [[0.6, "c06"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(NICHE), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1525, 760], dur: 0.05 }],
    ...PV.tap(0.4, UI.view("Marker\\s*heatmap"), { move: 0.9 }),
    [2.2, { do: "wait", until: drawn(/Mean expression by neighborhood/), label: "the markers", max: 60 }],
    [2.4, { do: "move", to: [1525, 900], dur: 0.9 }],
    [6.2, { do: "ring", sel: UI.box(NICHE, "domain_3", "CD20"), dur: 3.8, focus: false }],
  ],
});
